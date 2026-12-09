#!/usr/bin/env python3
"""Acompanhante: exclusão com paciente, paciente opcional e desjejum."""
import os
import sys
import unittest
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import (  # noqa: E402
    NutPaciente, NutMapaRefeicao, NutRefeicaoAcompanhante, NutRefeicaoFuncionario,
)
from nutricao_service import (  # noqa: E402
    excluir_lancamento_acompanhante,
    garantir_acompanhantes_do_dia,
    resolver_partes_acompanhante,
)


class RefeicaoAcompanhanteDesjejumTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def test_resolver_inclui_desjejum(self):
        partes = resolver_partes_acompanhante(
            date(2026, 1, 1),
            fl_almoco=False,
            fl_jantar=False,
            fl_desjejum=True,
            agora=__import__('datetime').datetime(2026, 1, 2, 12, 0, 0),
        )
        self.assertEqual(len(partes), 1)
        self.assertTrue(partes[0]['fl_desjejum'])
        self.assertFalse(partes[0]['fl_almoco'])
        self.assertFalse(partes[0]['fl_jantar'])

    def test_paginas_tem_desjejum_e_exclusao_liberada(self):
        acomp = self.client.get('/nutricao/refeicao-acompanhante').get_data(as_text=True)
        self.assertIn('Desjejum', acomp)
        self.assertIn('Nome paciente</label>', acomp)
        self.assertNotIn('Nome paciente *', acomp)
        self.assertNotIn('Só é removido quando o paciente sair do mapa', acomp)
        self.assertIn('ac-fl-desjejum', acomp)
        func = self.client.get('/nutricao/refeicoes-funcionarios').get_data(as_text=True)
        self.assertIn('fn-fl-desjejum', func)
        self.assertLess(func.index('Desjejum'), func.index('Almoço'))

    def test_cadastro_sem_paciente_e_com_desjejum(self):
        hoje = date.today().isoformat()
        resp = self.client.post('/nutricao/api/refeicao-acompanhantes', json={
            'nome_acompanhante': 'MARIA',
            'refeicao': 'BRANDA',
            'quantidade': 1,
            'data_refeicao': hoje,
            'fl_desjejum': True,
            'fl_almoco': True,
            'fl_jantar': False,
        })
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertTrue(body.get('ok'))
        row = NutRefeicaoAcompanhante.query.get(body['id'])
        self.assertIsNone(row.paciente_id)
        self.assertTrue(row.fl_desjejum)
        self.assertTrue(row.fl_almoco)
        self.assertFalse(row.fl_jantar)

        resp_f = self.client.post('/nutricao/api/refeicao-funcionarios', json={
            'nome': 'JOAO',
            'refeicao': 'BRANDA',
            'quantidade': 1,
            'data_refeicao': hoje,
            'fl_desjejum': True,
            'fl_almoco': False,
            'fl_jantar': True,
        })
        self.assertEqual(resp_f.status_code, 200, resp_f.get_data(as_text=True))
        func = NutRefeicaoFuncionario.query.get(resp_f.get_json()['id'])
        self.assertTrue(func.fl_desjejum)
        self.assertFalse(func.fl_almoco)
        self.assertTrue(func.fl_jantar)

    def test_exclui_lancamento_vinculado_e_nao_recria(self):
        hoje = date.today()
        amanha = hoje + timedelta(days=1)
        pac = NutPaciente(nome='MARLY MADALENA', ativo=True)
        db.session.add(pac)
        db.session.flush()
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje, paciente_id=pac.id, nome=pac.nome, ativo=True,
            fl_almoco=True, clinica='CM', leito='1',
        ))
        db.session.add(NutMapaRefeicao(
            data_refeicao=amanha, paciente_id=pac.id, nome=pac.nome, ativo=True,
            fl_almoco=True, clinica='CM', leito='1',
        ))
        row = NutRefeicaoAcompanhante(
            nome_acompanhante='MARIA',
            paciente_id=pac.id,
            refeicao='BRANDA',
            quantidade=1,
            data_refeicao=hoje,
            fl_desjejum=False,
            fl_almoco=True,
            fl_jantar=False,
            ativo=True,
        )
        db.session.add(row)
        db.session.commit()

        resp = self.client.delete(f'/nutricao/api/refeicao-acompanhantes/{row.id}')
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        db.session.refresh(row)
        self.assertFalse(row.ativo)
        self.assertEqual(row.motivo_saida, 'Exclusão')

        garantir_acompanhantes_do_dia(amanha)
        db.session.commit()
        ativos = NutRefeicaoAcompanhante.query.filter_by(
            paciente_id=pac.id, ativo=True,
        ).count()
        self.assertEqual(ativos, 0)

    def test_serie_continua_se_nao_excluir(self):
        hoje = date.today()
        amanha = hoje + timedelta(days=1)
        pac = NutPaciente(nome='PAC CONTINUA', ativo=True)
        db.session.add(pac)
        db.session.flush()
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje, paciente_id=pac.id, nome=pac.nome, ativo=True,
            clinica='CM', leito='2',
        ))
        db.session.add(NutMapaRefeicao(
            data_refeicao=amanha, paciente_id=pac.id, nome=pac.nome, ativo=True,
            clinica='CM', leito='2',
        ))
        db.session.add(NutRefeicaoAcompanhante(
            nome_acompanhante='ANA',
            paciente_id=pac.id,
            refeicao='BRANDA',
            quantidade=1,
            data_refeicao=hoje,
            fl_almoco=True,
            fl_jantar=True,
            ativo=True,
        ))
        db.session.commit()
        garantir_acompanhantes_do_dia(amanha)
        db.session.commit()
        copia = NutRefeicaoAcompanhante.query.filter_by(
            paciente_id=pac.id, data_refeicao=amanha, ativo=True,
        ).first()
        self.assertIsNotNone(copia)
        self.assertEqual(copia.nome_acompanhante, 'ANA')
        excluir_lancamento_acompanhante(copia)
        db.session.commit()
        self.assertFalse(copia.ativo)


if __name__ == '__main__':
    unittest.main()
