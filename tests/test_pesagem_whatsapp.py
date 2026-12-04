#!/usr/bin/env python3
"""Conf. WhatsApp da pesagem: totais por cadastro, destinos e envio diário."""
import os
import sys
import unittest
from datetime import date, datetime, time as dt_time
from unittest.mock import patch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
os.environ['PESAGEM_WA_DISABLE'] = '1'

from app import create_app, ensure_pesagem_schema  # noqa: E402
from models import db, Usuario  # noqa: E402
from models_pesagem import (  # noqa: E402
    PesagemBalanca,
    PesagemCliente,
    PesagemLeitura,
    PesagemWhatsAppDestino,
    PesagemWhatsAppEnvio,
)
from password_utils import generate_password_hash  # noqa: E402
from whatsapp_pesagem import (  # noqa: E402
    eh_ultimo_dia_mes,
    formatar_kg,
    meses_fechados,
    montar_mensagem,
    normalizar_telefone,
    parse_mes_fechado,
    pdf_fechamento_mes,
    process_scheduled_sends,
    totais_liquido_do_dia,
    totais_liquido_do_periodo,
)


class PesagemWhatsAppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.app.config['WTF_CSRF_ENABLED'] = False
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()
        ensure_pesagem_schema()
        cls.client = cls.app.test_client()
        user = Usuario(
            nome='Admin Pesagem',
            email='pesagem-wa@test.local',
            senha=generate_password_hash('admin'),
            tipo='admin',
            is_master=True,
            perm_pesagem=True,
            ativo=True,
        )
        db.session.add(user)
        db.session.commit()
        cls.user_id = user.id

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def setUp(self):
        with self.client.session_transaction() as sess:
            sess['user_id'] = self.user_id
        PesagemLeitura.query.delete()
        PesagemWhatsAppEnvio.query.delete()
        PesagemWhatsAppDestino.query.delete()
        PesagemCliente.query.delete()
        PesagemBalanca.query.delete()
        db.session.commit()

    def _criar_leitura(self, cliente, peso_bruto, quando, peso=None):
        cli = PesagemCliente.query.filter_by(nome=cliente).first()
        if not cli:
            cli = PesagemCliente(nome=cliente)
            db.session.add(cli)
            db.session.flush()
        bal = PesagemBalanca.query.filter_by(codigo='BAL-01').first()
        if not bal:
            bal = PesagemBalanca(codigo='BAL-01', nome='Principal', ativo=True)
            db.session.add(bal)
            db.session.flush()
        liquido = peso if peso is not None else peso_bruto
        leitura = PesagemLeitura(
            balanca_id=bal.id,
            balanca_codigo=bal.codigo,
            peso=liquido,
            unidade='kg',
            tara=0.0,
            peso_bruto=peso_bruto,
            peso_liquido=liquido,
            estavel=True,
            origem='agente',
            cliente_id=cli.id,
            cliente_nome=cli.nome,
            data_leitura=quando,
        )
        db.session.add(leitura)
        db.session.commit()
        return leitura

    def test_normalizar_telefone_br(self):
        self.assertEqual(normalizar_telefone('(21) 99999-1234'), '5521999991234')
        self.assertEqual(normalizar_telefone('21999991234'), '5521999991234')
        self.assertEqual(normalizar_telefone('5521999991234'), '5521999991234')

    def test_soma_liquido_por_cadastro(self):
        hoje = date.today()
        base = datetime.combine(hoje, dt_time(8, 0))
        for i in range(10):
            self._criar_leitura('CCD', 12.5, base.replace(hour=8, minute=i), peso=10.0)
        self._criar_leitura('OUTRO', 4.0, base.replace(hour=10), peso=3.0)
        totais = {t['nome']: t for t in totais_liquido_do_dia(hoje)}
        self.assertEqual(totais['CCD']['quantidade'], 10)
        self.assertAlmostEqual(totais['CCD']['total'], 100.0, places=3)
        self.assertAlmostEqual(totais['OUTRO']['total'], 3.0, places=3)

    def test_mensagem_totais_usa_liquido(self):
        hoje = date.today()
        self._criar_leitura('CCD', 12.0, datetime.combine(hoje, dt_time(9, 0)), peso=10.0)
        self._criar_leitura('CCD', 7.5, datetime.combine(hoje, dt_time(10, 0)), peso=5.5)
        corpo = montar_mensagem('Resumo da pesagem de hoje:', totais_liquido_do_dia(hoje), hoje)
        self.assertIn('Resumo da pesagem de hoje:', corpo)
        self.assertIn('CCD --- total 15,500 kg', corpo)
        self.assertNotIn('19,500 kg', corpo)

    def test_formatar_kg(self):
        self.assertEqual(formatar_kg(125.5), '125,500 kg')

    def test_pagina_menu_e_enviar_para(self):
        r = self.client.get('/pesagem/whatsapp')
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('Conf. WhatsApp', html)
        self.assertIn('Enviar para', html)
        self.assertIn('QR Code', html)
        self.assertIn('Desconectar', html)
        self.assertIn('btnWaLogout', html)
        self.assertIn('/api/pesagem/whatsapp/logout', html)
        self.assertIn('WhatsApp Web interno', html)
        self.assertIn('waConnected', html)
        self.assertNotIn('id="btnWaLogout" hidden', html)
        self.assertIn('d-nome', html)
        self.assertIn('d-telefone', html)
        self.assertIn('d-hora', html)
        self.assertIn('d-mensagem', html)
        self.assertIn('Total líquido', html)

    def test_logout_desabilitado_no_ambiente_de_teste(self):
        from whatsapp_pesagem import logout_whatsapp
        result = logout_whatsapp()
        self.assertFalse(result.get('ok'))
        self.assertIn('desabilitado', (result.get('error') or '').lower())

    def test_crud_destino(self):
        r = self.client.post('/api/pesagem/whatsapp/destinos', json={
            'nome': 'Supervisor',
            'telefone': '21988887777',
            'hora': '20:30',
            'mensagem': 'Totais do dia',
            'ativo': True,
        })
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertTrue(data['ok'])
        dest = data['destino']
        self.assertEqual(dest['telefone'], '5521988887777')
        self.assertEqual(dest['hora'], '20:30')
        did = dest['id']

        r = self.client.put('/api/pesagem/whatsapp/destinos/%s' % did, json={
            'nome': 'Supervisor Noite',
            'telefone': '21988887777',
            'hora': '21:00',
            'mensagem': 'Fechamento',
            'ativo': True,
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['destino']['nome'], 'Supervisor Noite')

        r = self.client.delete('/api/pesagem/whatsapp/destinos/%s' % did)
        self.assertEqual(r.status_code, 200)
        r = self.client.get('/api/pesagem/whatsapp/destinos')
        self.assertEqual(r.get_json()['destinos'], [])

    def test_preview_api(self):
        hoje = date.today()
        self._criar_leitura('CCD', 8.0, datetime.combine(hoje, dt_time(11, 0)))
        r = self.client.get('/api/pesagem/whatsapp/preview', query_string={
            'mensagem': 'Bom dia',
            'data': hoje.isoformat(),
        })
        self.assertEqual(r.status_code, 200)
        corpo = r.get_json()['corpo']
        self.assertIn('Bom dia', corpo)
        self.assertIn('CCD --- total 8,000 kg', corpo)

    def test_agendador_envia_uma_vez_no_horario(self):
        hoje = date(2026, 6, 15)
        self._criar_leitura('CCD', 4.0, datetime.combine(hoje, dt_time(7, 0)))
        dest = PesagemWhatsAppDestino(
            nome='Operador',
            telefone='5521999990000',
            hora=dt_time(18, 0),
            mensagem='Fechamento',
            ativo=True,
        )
        db.session.add(dest)
        db.session.commit()
        enviados = []

        def fake_send(telefone, texto):
            enviados.append((telefone, texto))
            return {'ok': True}

        agora = datetime.combine(hoje, dt_time(18, 0, 10))
        first = process_scheduled_sends(now=agora, sender=fake_send)
        second = process_scheduled_sends(now=agora, sender=fake_send)
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0]['ok'])
        self.assertEqual(second, [])
        self.assertEqual(len(enviados), 1)
        self.assertIn('CCD --- total 4,000 kg', enviados[0][1])
        self.assertIn('Fechamento', enviados[0][1])

    def test_agendador_ignora_horario_diferente(self):
        dest = PesagemWhatsAppDestino(
            nome='Operador',
            telefone='5521999990000',
            hora=dt_time(7, 0),
            mensagem='Manhã',
            ativo=True,
        )
        db.session.add(dest)
        db.session.commit()
        enviados = []
        agora = datetime.combine(date.today(), dt_time(18, 0))
        result = process_scheduled_sends(now=agora, sender=lambda t, m: enviados.append(1) or {'ok': True})
        self.assertEqual(result, [])
        self.assertEqual(enviados, [])

    def test_ultimo_dia_do_mes(self):
        self.assertTrue(eh_ultimo_dia_mes(date(2026, 1, 31)))
        self.assertTrue(eh_ultimo_dia_mes(date(2026, 4, 30)))
        self.assertTrue(eh_ultimo_dia_mes(date(2026, 2, 28)))
        self.assertTrue(eh_ultimo_dia_mes(date(2028, 2, 29)))
        self.assertFalse(eh_ultimo_dia_mes(date(2026, 1, 30)))
        self.assertFalse(eh_ultimo_dia_mes(date(2028, 2, 28)))

    def test_fechamento_mensal_soma_o_periodo_e_envia_pdf_uma_vez(self):
        self._criar_leitura('CCD', 12.0, datetime(2026, 1, 2, 9, 0), peso=10.0)
        self._criar_leitura('CCD', 8.0, datetime(2026, 1, 31, 18, 0), peso=5.0)
        self._criar_leitura('HOTEL', 3.0, datetime(2026, 1, 15, 11, 0), peso=3.0)
        self._criar_leitura('FORA', 9.0, datetime(2025, 12, 31, 23, 0), peso=9.0)
        totais = {t['nome']: t for t in totais_liquido_do_periodo(date(2026, 1, 1), date(2026, 1, 31))}
        self.assertAlmostEqual(totais['CCD']['total'], 15.0, places=3)
        self.assertEqual(totais['CCD']['quantidade'], 2)
        self.assertNotIn('FORA', totais)
        vazio = PesagemCliente(nome='SEM MOVIMENTO')
        db.session.add(vazio)
        db.session.commit()
        pdf, fechados, inicio = pdf_fechamento_mes(date(2026, 1, 31))
        por_nome = {t['nome']: t for t in fechados}
        self.assertAlmostEqual(por_nome['CCD']['total'], 15.0, places=3)
        self.assertAlmostEqual(por_nome['HOTEL']['total'], 3.0, places=3)
        self.assertEqual(por_nome['FORA']['total'], 0)
        self.assertEqual(por_nome['SEM MOVIMENTO']['total'], 0)
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertIn(b'Fechamento mensal', pdf)
        self.assertIn(b'Contrato', pdf)
        self.assertIn(b'CCD', pdf)
        self.assertIn(b'HOTEL', pdf)
        self.assertIn(b'FORA', pdf)
        self.assertIn(b'SEM MOVIMENTO', pdf)
        self.assertIn(b'15,000', pdf)
        self.assertEqual(inicio, date(2026, 1, 1))

        dest = PesagemWhatsAppDestino(
            nome='Financeiro',
            telefone='5521999990000',
            hora=dt_time(18, 0),
            mensagem='Dia',
            ativo=True,
        )
        db.session.add(dest)
        db.session.commit()
        docs = []

        def fake_texto(telefone, texto):
            return {'ok': True}

        def fake_doc(telefone, arquivo, filename, caption=''):
            docs.append((telefone, arquivo, filename, caption))
            return {'ok': True}

        agora = datetime(2026, 1, 31, 18, 0, 5)
        primeiro = process_scheduled_sends(now=agora, sender=fake_texto, document_sender=fake_doc)
        segundo = process_scheduled_sends(now=agora, sender=fake_texto, document_sender=fake_doc)
        fechamentos = [item for item in primeiro if item.get('tipo') == 'fechamento']
        self.assertEqual(len(fechamentos), 1)
        self.assertTrue(fechamentos[0]['ok'])
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0][2], 'fechamento-pesagem-2026-01.pdf')
        self.assertIn('01/2026', docs[0][3])
        self.assertTrue(docs[0][1].startswith(b'%PDF'))
        self.assertEqual([item for item in segundo if item.get('tipo') == 'fechamento'], [])

        meio = process_scheduled_sends(
            now=datetime(2026, 1, 15, 18, 0),
            sender=fake_texto,
            document_sender=fake_doc,
        )
        self.assertEqual(len(docs), 1)
        self.assertFalse(any(item.get('tipo') == 'fechamento' for item in meio))

    def test_mes_fechado_rejeita_mes_em_aberto(self):
        hoje = date(2026, 12, 4)
        fim, erro = parse_mes_fechado('2026-12', hoje=hoje)
        self.assertIsNone(fim)
        self.assertIn('não fechou', erro)
        fim, erro = parse_mes_fechado('2026-11', hoje=hoje)
        self.assertEqual(fim, date(2026, 11, 30))
        self.assertIsNone(erro)
        ultimo, erro = parse_mes_fechado('2026-12', hoje=date(2026, 12, 31))
        self.assertEqual(ultimo, date(2026, 12, 31))
        self.assertIsNone(erro)
        opcoes = meses_fechados(hoje=hoje, quantidade=2)
        self.assertEqual([item['value'] for item in opcoes], ['2026-11', '2026-10'])
        self.assertEqual(opcoes[0]['label'], 'Novembro/2026')

    def test_pagina_whatsapp_tem_envio_de_fechamento(self):
        r = self.client.get('/pesagem/whatsapp')
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('Enviar fechamento', html)
        self.assertIn('id="fechMes"', html)
        self.assertIn('linhaFechamento', html)
        primeiro = meses_fechados(quantidade=1)[0]
        self.assertIn(primeiro['label'], html)
        self.assertIn('value="%s"' % primeiro['value'], html)

    def test_enviar_fechamento_da_linha_no_mes_escolhido(self):
        self._criar_leitura('CCD', 10.0, datetime(2020, 6, 10, 8, 0), peso=7.5)
        db.session.add(PesagemCliente(nome='SEM MOVIMENTO'))
        dest = PesagemWhatsAppDestino(
            nome='Financeiro',
            telefone='5521999990000',
            hora=dt_time(18, 0),
            mensagem='Dia',
            ativo=True,
        )
        db.session.add(dest)
        db.session.commit()
        docs = []

        def fake_doc(telefone, arquivo, filename, caption=''):
            docs.append((telefone, arquivo, filename, caption))
            return {'ok': True}

        with patch('whatsapp_pesagem.send_whatsapp_documento', side_effect=fake_doc):
            aberto = self.client.post(
                '/api/pesagem/whatsapp/enviar-fechamento/%d' % dest.id,
                json={'mes': '2090-01'},
            )
            self.assertEqual(aberto.status_code, 400)
            self.assertEqual(docs, [])
            ok = self.client.post(
                '/api/pesagem/whatsapp/enviar-fechamento/%d' % dest.id,
                json={'mes': '2020-06'},
            )
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.get_json()['ok'])
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0][0], '5521999990000')
        self.assertEqual(docs[0][2], 'fechamento-pesagem-2020-06.pdf')
        self.assertIn(b'CCD', docs[0][1])
        self.assertIn(b'SEM MOVIMENTO', docs[0][1])
        self.assertIn(b'7,500', docs[0][1])
        self.assertIn('06/2020', docs[0][3])


if __name__ == '__main__':
    unittest.main()
