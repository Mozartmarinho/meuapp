#!/usr/bin/env python3
"""Solução do chamado finalizado entra na base de conhecimentos."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
os.environ['PESAGEM_WA_DISABLE'] = '1'

from app import create_app  # noqa: E402
from models import (  # noqa: E402
    Chamado,
    ChamadoAtendimento,
    ChamadoConhecimento,
    ChamadoMensagem,
    Cliente,
    Equipamento,
    Usuario,
    db,
)
from password_utils import generate_password_hash  # noqa: E402


class ConhecimentoFinalizacaoTest(unittest.TestCase):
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
        ChamadoMensagem.query.delete()
        ChamadoAtendimento.query.delete()
        ChamadoConhecimento.query.delete()
        Chamado.query.delete()
        Equipamento.query.delete()
        Usuario.query.delete()
        Cliente.query.delete()
        db.session.commit()
        self.cli = Cliente(nome='Hospital Teste', ativo=True, habilitado_chamados=True)
        db.session.add(self.cli)
        db.session.commit()
        self.tec = Usuario(
            nome='Carlos Técnico',
            email='carlos-kb@example.com',
            senha=generate_password_hash('x'),
            ativo=True,
            perm_chamados=True,
        )
        db.session.add(self.tec)
        db.session.commit()
        self.eq = Equipamento(
            nome_equipamento='Notebook Dell',
            marca='Dell',
            modelo='Latitude 5420',
            numero_serie='SN-KB-1',
            patrimonio='PAT-4410',
            local='Recepção',
            cliente_id=self.cli.id,
            ativo=True,
        )
        db.session.add(self.eq)
        db.session.commit()

    def _chamado(self, **kwargs):
        dados = dict(
            numero_chamado='OS880001',
            cliente_id=self.cli.id,
            tipo_servico='Manutenção',
            descricao='Não liga a tela',
            status='Pendente',
            tecnico_id=self.tec.id,
            equipamento_id=self.eq.id,
            equipamento='Notebook Dell',
            patrimonio='PAT-4410',
            canal_abertura='E-mail',
            contato_abertura=self.tec.email,
        )
        dados.update(kwargs)
        row = Chamado(**dados)
        db.session.add(row)
        db.session.commit()
        return row

    def _client(self):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess['user_id'] = self.tec.id
            sess['user_name'] = self.tec.nome
        return client

    def test_finalizar_grava_solucao_do_equipamento(self):
        chamado = self._chamado()
        r = self._client().post(
            '/api/chamados/%s/atender' % chamado.id,
            data={'acao': 'finalizar', 'atendimento_notas': 'Troquei o flat do vídeo'},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json().get('ok'))
        rows = ChamadoConhecimento.query.filter_by(chamado_id=chamado.id).all()
        self.assertEqual(len(rows), 1)
        artigo = rows[0]
        self.assertIn('Notebook Dell', artigo.titulo)
        self.assertIn('PAT-4410', artigo.equipamento_rotulo)
        self.assertIn('Latitude 5420', artigo.equipamento_rotulo)
        self.assertIn('Troquei o flat do vídeo', artigo.corpo)
        self.assertIn('Não liga a tela', artigo.corpo)
        self.assertEqual(artigo.equipamento_id, self.eq.id)
        self.assertIn('PAT-4410', artigo.tags)

    def test_busca_por_equipamento_e_exclusao(self):
        chamado = self._chamado()
        client = self._client()
        r = client.post(
            '/api/chamados/%s/atender' % chamado.id,
            data={'acao': 'finalizar', 'atendimento_notas': 'Reinstalei o driver de vídeo'},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        artigo = ChamadoConhecimento.query.filter_by(chamado_id=chamado.id).one()
        pagina = client.get('/conhecimentos?q=PAT-4410')
        self.assertEqual(pagina.status_code, 200)
        html = pagina.get_data(as_text=True)
        self.assertIn('Notebook Dell', html)
        self.assertIn('PAT-4410', html)
        self.assertIn('Excluir', html)
        self.assertNotIn('menu-label">Recursos', html)
        por_solucao = client.get('/conhecimentos?q=driver')
        self.assertIn('Notebook Dell', por_solucao.get_data(as_text=True))
        detalhe = client.get('/conhecimentos/%s' % artigo.id)
        self.assertIn('Reinstalei o driver de vídeo', detalhe.get_data(as_text=True))
        self.assertIn('Latitude 5420', detalhe.get_data(as_text=True))
        fora = client.get('/conhecimentos?q=impressora-inexistente')
        self.assertNotIn('Notebook Dell', fora.get_data(as_text=True))
        exclusao = client.post('/conhecimentos/%s/excluir' % artigo.id)
        self.assertEqual(exclusao.status_code, 302)
        self.assertIsNone(ChamadoConhecimento.query.get(artigo.id))

    def test_sem_solucao_nao_entra_e_nova_finalizacao_atualiza(self):
        chamado = self._chamado(numero_chamado='OS880002')
        client = self._client()
        r = client.post(
            '/api/chamados/%s/atender' % chamado.id,
            data={'acao': 'finalizar', 'atendimento_notas': '   '},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(ChamadoConhecimento.query.count(), 0)
        r = client.post(
            '/api/chamados/%s/atender' % chamado.id,
            data={'acao': 'finalizar', 'atendimento_notas': 'Limpei o cooler'},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        r = client.post(
            '/api/chamados/%s/atender' % chamado.id,
            data={'acao': 'finalizar', 'atendimento_notas': 'Troquei a pasta térmica'},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        rows = ChamadoConhecimento.query.filter_by(chamado_id=chamado.id).all()
        self.assertEqual(len(rows), 1)
        self.assertIn('Troquei a pasta térmica', rows[0].corpo)
        self.assertNotIn('Limpei o cooler', rows[0].corpo)

    def test_importa_finalizados_antigos_uma_vez(self):
        from models import ChamadoConfig
        from routes import importar_solucoes_finalizadas

        cfg = ChamadoConfig.query.first()
        if cfg is None:
            cfg = ChamadoConfig(encaminhar_ativo=False, conhecimentos_importados=False)
            db.session.add(cfg)
        cfg.conhecimentos_importados = False
        db.session.commit()
        chamado = self._chamado(
            numero_chamado='OS880010',
            status='Atendido',
            atendimento_notas='Troquei o teclado',
        )
        sem_nota = self._chamado(numero_chamado='OS880011', status='Atendido')
        self.assertEqual(importar_solucoes_finalizadas(), 1)
        artigo = ChamadoConhecimento.query.filter_by(chamado_id=chamado.id).one()
        self.assertIn('Troquei o teclado', artigo.corpo)
        self.assertIn('PAT-4410', artigo.equipamento_rotulo)
        self.assertIsNone(
            ChamadoConhecimento.query.filter_by(chamado_id=sem_nota.id).first()
        )
        db.session.delete(artigo)
        db.session.commit()
        self.assertEqual(importar_solucoes_finalizadas(), 0)
        self.assertIsNone(ChamadoConhecimento.query.filter_by(chamado_id=chamado.id).first())


if __name__ == '__main__':
    unittest.main()
