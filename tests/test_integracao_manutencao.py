#!/usr/bin/env python3
"""Encaminhamento de Obra/Elétrica para a API do MeuSGS e auditoria do retorno."""
import hashlib
import hmac
import json
import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
os.environ['SGS_MANUTENCAO_CHAVE'] = 'chave-teste'
os.environ['SGS_MANUTENCAO_WEBHOOK_SEGREDO'] = 'segredo-teste'

from app import create_app  # noqa: E402
from integracao_manutencao import (  # noqa: E402
    IntegracaoEvento,
    IntegracaoManutencao,
    aplicar_retorno,
    assinatura_confere,
    montar_servico,
    numero_os_api,
    setor_vai_integracao,
    texto_para_whatsapp,
)
from models import Chamado, ChamadoFoto, Cliente, Usuario, db, now_brasilia  # noqa: E402
from password_utils import generate_password_hash  # noqa: E402


class IntegracaoManutencaoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def setUp(self):
        IntegracaoEvento.query.delete()
        IntegracaoManutencao.query.delete()
        ChamadoFoto.query.delete()
        Chamado.query.delete()
        Usuario.query.delete()
        Cliente.query.delete()
        db.session.commit()
        self.cli = Cliente(nome='Hospital Teste', ativo=True, habilitado_chamados=True)
        db.session.add(self.cli)
        db.session.commit()

    def _usuario(self, nome='Ana'):
        user = Usuario(
            nome=nome,
            email='%s@example.com' % nome.lower(),
            senha=generate_password_hash('x'),
            ativo=True,
            perm_chamados=True,
        )
        db.session.add(user)
        db.session.commit()
        return user

    def _chamado(self, user, numero='OS543527'):
        chamado = Chamado(
            numero_chamado=numero,
            cliente_id=self.cli.id,
            tipo_servico='Manutenção',
            descricao='Torneira',
            status='Pendente',
            tecnico_id=user.id,
        )
        db.session.add(chamado)
        db.session.commit()
        return chamado

    def _login(self, user):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess['user_id'] = user.id
            sess['user_name'] = user.nome
        return client

    def test_setores_e_numero_e_data_no_servico(self):
        self.assertEqual(setor_vai_integracao('Obra'), 'Obra')
        self.assertEqual(setor_vai_integracao('Elétrica'), 'Elétrica')
        self.assertEqual(setor_vai_integracao('eletrico'), 'Elétrica')
        self.assertEqual(setor_vai_integracao('Informática'), '')
        self.assertEqual(setor_vai_integracao('Compras'), '')
        self.assertEqual(numero_os_api('OS543527'), 'OS543527')
        servico = montar_servico('Trocar a torneira', now_brasilia())
        self.assertTrue(servico.startswith('Data: '))
        self.assertIn('Trocar a torneira', servico)

    def test_encaminhar_obra_envia_os_servico_e_foto_sem_tecnico(self):
        user = self._usuario()
        chamado = self._chamado(user)
        pasta = os.path.join(ROOT, 'static', 'uploads', 'chamados')
        os.makedirs(pasta, exist_ok=True)
        nome = 'ch_teste_integracao.jpg'
        caminho = os.path.join(pasta, nome)
        with open(caminho, 'wb') as arquivo:
            arquivo.write(b'\xff\xd8\xff' + b'foto-teste')
        self.addCleanup(lambda: os.path.exists(caminho) and os.remove(caminho))
        db.session.add(ChamadoFoto(
            chamado_id=chamado.id,
            caminho='uploads/chamados/%s' % nome,
            nome_original='vazamento.jpg',
            tipo='encaminhamento',
        ))
        db.session.commit()
        capturado = {}

        def falso(method, path, payload=None, timeout=25):
            capturado['method'] = method
            capturado['path'] = path
            capturado['payload'] = payload
            return 201, {
                'numero_os': payload['numero_os'],
                'situacao': 'aguardando_aceite',
                'recebido_em': '2026-12-09T18:21:00.000Z',
                'duplicado': False,
            }

        with patch('integracao_manutencao._http_json', side_effect=falso):
            resp = self._login(user).post('/api/chamados/%s/atender' % chamado.id, data={
                'acao': 'encaminhar',
                'setor_destino': 'Obra',
                'tecnico_destino_id': '999',
                'instrucoes': 'Consertar o vazamento da pia',
            })
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertIn('integração', resp.get_json()['message'])
        db.session.refresh(chamado)
        self.assertEqual(chamado.setor_destino, 'Obra')
        self.assertEqual(chamado.status, 'Encaminhado')
        self.assertIsNone(chamado.atribuido_usuario_id)
        self.assertEqual(capturado['path'], '/chamados')
        self.assertEqual(capturado['payload']['numero_os'], 'OS543527')
        self.assertEqual(capturado['payload']['setor'], 'Obra')
        self.assertIn('Consertar o vazamento da pia', capturado['payload']['servico'])
        self.assertTrue(capturado['payload']['servico'].startswith('Data: '))
        self.assertEqual(capturado['payload']['solicitante'], 'Hospital Teste')
        self.assertEqual(len(capturado['payload']['fotos']), 1)
        self.assertEqual(capturado['payload']['fotos'][0]['nome'], 'vazamento.jpg')
        self.assertTrue(capturado['payload']['fotos'][0]['base64'])
        row = IntegracaoManutencao.query.filter_by(chamado_id=chamado.id).one()
        self.assertTrue(row.envio_ok)
        self.assertEqual(row.situacao, 'aguardando_aceite')
        self.assertNotIn(capturado['payload']['fotos'][0]['base64'], row.payload_envio_json or '')
        self.assertGreaterEqual(IntegracaoEvento.query.filter_by(integracao_id=row.id).count(), 1)

    def test_encaminhar_informatica_nao_chama_api(self):
        user = self._usuario('Bruno')
        chamado = self._chamado(user, 'OS100001')
        with patch('integracao_manutencao._http_json') as http:
            resp = self._login(user).post('/api/chamados/%s/atender' % chamado.id, data={
                'acao': 'encaminhar',
                'setor_destino': 'Informática',
                'instrucoes': 'Trocar o mouse',
            })
        self.assertEqual(resp.status_code, 200, resp.get_json())
        http.assert_not_called()
        self.assertEqual(IntegracaoManutencao.query.count(), 0)

    def test_aviso_grava_os_data_foto_e_quem_fez(self):
        user = self._usuario('Carla')
        chamado = self._chamado(user, 'OS200002')
        row = IntegracaoManutencao(
            chamado_id=chamado.id,
            numero_os='OS200002',
            setor='Elétrica',
            envio_ok=True,
            situacao='em_atendimento',
            enviado_em=now_brasilia(),
        )
        db.session.add(row)
        db.session.commit()
        payload = {
            'evento': 'concluido',
            'enviado_em': '2026-12-09T19:00:05.000Z',
            'numero_os': 'OS200002',
            'situacao': 'concluido',
            'os_sgs': {'numero': '0000100975'},
            'atendimento': {
                'executado_por': ['João Silva'],
                'concluido_em': '2026-12-09T18:00:00.000Z',
                'o_que_foi_feito': 'Troca do reparo',
            },
            'fotos_servico': [
                {'url': 'https://meusgs.saogeraldoservice.com/foto.jpg', 'nome': 'depois.jpg', 'descricao': 'Depois'},
            ],
        }
        corpo = json.dumps(payload).encode('utf-8')
        assinatura = 'sha256=' + hmac.new(b'segredo-teste', corpo, hashlib.sha256).hexdigest()
        with patch('integracao_manutencao.baixar_fotos_servico', return_value=[{
            'nome': 'depois.jpg',
            'caminho': 'uploads/integracao/OS200002_1.jpg',
            'descricao': 'Depois',
        }]):
            ruim = self.app.test_client().post(
                '/api/integracoes/manutencao/aviso',
                data=corpo,
                headers={'Content-Type': 'application/json', 'X-SGS-Assinatura': 'sha256=errada'},
            )
            self.assertEqual(ruim.status_code, 401)
            ok = self.app.test_client().post(
                '/api/integracoes/manutencao/aviso',
                data=corpo,
                headers={
                    'Content-Type': 'application/json',
                    'X-SGS-Assinatura': assinatura,
                    'X-SGS-Evento': 'concluido',
                },
            )
        self.assertEqual(ok.status_code, 200, ok.get_json())
        db.session.refresh(row)
        self.assertEqual(row.situacao, 'concluido')
        self.assertEqual(row.os_sgs, '0000100975')
        self.assertEqual(row.executado_por, 'João Silva')
        self.assertIsNotNone(row.concluido_em)
        self.assertEqual(row.o_que_foi_feito, 'Troca do reparo')
        fotos = json.loads(row.fotos_retorno_json)
        self.assertEqual(fotos[0]['caminho'], 'uploads/integracao/OS200002_1.jpg')
        self.assertTrue(assinatura_confere(corpo, assinatura, 'segredo-teste'))
        self.assertFalse(assinatura_confere(corpo, 'sha256=errada', 'segredo-teste'))

    def test_retorno_sem_chamado_responde_404(self):
        corpo = json.dumps({'numero_os': 'OS999999', 'situacao': 'concluido'}).encode('utf-8')
        assinatura = 'sha256=' + hmac.new(b'segredo-teste', corpo, hashlib.sha256).hexdigest()
        resp = self.app.test_client().post(
            '/api/integracoes/manutencao/aviso',
            data=corpo,
            headers={'Content-Type': 'application/json', 'X-SGS-Assinatura': assinatura},
        )
        self.assertEqual(resp.status_code, 404)

    def test_aplicar_retorno_e_pagina(self):
        user = self._usuario('Dora')
        chamado = self._chamado(user, 'OS300003')
        row = IntegracaoManutencao(
            chamado_id=chamado.id,
            numero_os='OS300003',
            setor='Obra',
            envio_ok=True,
            situacao='aguardando_aceite',
            enviado_em=now_brasilia(),
            servico='Data: 09/12/2026 15:21\nPintar a parede',
        )
        db.session.add(row)
        db.session.commit()
        aplicar_retorno(row, {
            'situacao': 'recusado',
            'recusa': {'motivo': 'Não é manutenção da lavanderia'},
        }, origem='consulta')
        db.session.commit()
        db.session.refresh(row)
        self.assertEqual(row.situacao, 'recusado')
        self.assertIn('lavanderia', row.recusa_motivo)
        pagina = self._login(user).get('/integracao-api')
        self.assertEqual(pagina.status_code, 200)
        html = pagina.get_data(as_text=True)
        self.assertIn('Integração (API)', html)
        self.assertIn('OS300003', html)
        self.assertIn('Pintar a parede', html)
        self.assertIn('Não é manutenção da lavanderia', html)
        self.assertIn('fa-whatsapp', html)
        self.assertIn('fa-trash', html)
        self.assertIn('data-apagar="%s"' % row.id, html)

    def test_apagar_tira_da_tabela_e_mantem_chamado(self):
        user = self._usuario('Eva')
        chamado = self._chamado(user, 'OS400004')
        row = IntegracaoManutencao(
            chamado_id=chamado.id,
            numero_os='OS400004',
            setor='Elétrica',
            envio_ok=False,
            envio_erro='MeuSGS respondeu 401: chave inválida',
            enviado_em=now_brasilia(),
            servico='Trocar o disjuntor',
        )
        db.session.add(row)
        db.session.commit()
        evento = IntegracaoEvento(
            integracao_id=row.id,
            direcao='envio',
            origem='post',
            sucesso=False,
            erro='chave inválida',
        )
        db.session.add(evento)
        db.session.commit()
        resp = self._login(user).post('/integracao-api/%s/apagar' % row.id)
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertIsNone(IntegracaoManutencao.query.get(row.id))
        self.assertEqual(IntegracaoEvento.query.filter_by(integracao_id=row.id).count(), 0)
        self.assertIsNotNone(Chamado.query.get(chamado.id))

    def test_whatsapp_envia_texto_da_os(self):
        user = self._usuario('Caio')
        chamado = self._chamado(user, 'OS500005')
        chamado.contato_abertura = '31988887777'
        row = IntegracaoManutencao(
            chamado_id=chamado.id,
            numero_os='OS500005',
            setor='Obra',
            envio_ok=True,
            situacao='aguardando_aceite',
            solicitante='Hospital Teste',
            servico='Data: 09/12/2026 15:21\nPintar a parede',
            enviado_em=now_brasilia(),
        )
        db.session.add(row)
        db.session.commit()
        self.assertIn('OS500005', texto_para_whatsapp(row))
        self.assertIn('Pintar a parede', texto_para_whatsapp(row))
        capturado = {}

        def falso(telefone, texto):
            capturado['telefone'] = telefone
            capturado['texto'] = texto
            return {'ok': True}

        with patch('whatsapp_pesagem.send_whatsapp', side_effect=falso):
            resp = self._login(user).post(
                '/integracao-api/%s/whatsapp' % row.id,
                json={'telefone': '31988887777'},
            )
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(capturado['telefone'], '31988887777')
        self.assertIn('Pintar a parede', capturado['texto'])
        menu = self._login(user).get('/chamados')
        self.assertIn('Integração (API)', menu.get_data(as_text=True))
        self.assertLess(
            menu.get_data(as_text=True).find('Integração (API)'),
            menu.get_data(as_text=True).find('Acesso remoto'),
        )
