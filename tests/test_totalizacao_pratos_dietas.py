#!/usr/bin/env python3
"""Totalização de pratos e dietas: dietas por clínica, uma página por refeição."""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from flask import render_template  # noqa: E402
from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import NutMapaRefeicao  # noqa: E402
from nutricao_service import totalizacao_pratos_dietas  # noqa: E402


class TotalizacaoPratosDietasTest(unittest.TestCase):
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
        db.session.query(NutMapaRefeicao).delete()
        hoje = date.today()
        pacientes = [
            ('Ana', 'CIRURGIA GERAL A', 'BRANDA', True, True),
            ('Bia', 'CIRURGIA GERAL A', 'BRANDA', True, False),
            ('Caio', 'CLINICA MEDICA B', 'LIQUIDA', True, True),
            ('Duda', 'CLINICA MEDICA B', 'BRANDA', False, True),
        ]
        for i, (nome, clinica, dieta, desj, alm) in enumerate(pacientes):
            db.session.add(NutMapaRefeicao(
                data_refeicao=hoje, nome=nome, clinica=clinica, leito=str(i + 1),
                dieta=dieta, fl_desjejum=desj, fl_almoco=alm, ativo=True,
            ))
        db.session.commit()

    def test_dietas_por_clinica(self):
        rel = totalizacao_pratos_dietas(
            date.today(), horarios=['desjejum', 'almoco'], totalizar='dietas',
        )
        self.assertEqual([b['meal'] for b in rel['blocos']], ['desjejum', 'almoco'])
        desj = rel['blocos'][0]
        self.assertEqual(desj['pacientes'], 3)
        tab = desj['tabelas'][0]
        self.assertEqual(
            [c['label'] for c in tab['colunas']],
            ['CIRURGIA GERAL A', 'CLINICA MEDICA B'],
        )
        branda = next(r for r in tab['linhas'] if r['nome'] == 'BRANDA')
        self.assertEqual((branda['c0'], branda['c1'], branda['total']), (2, 0, 2))
        self.assertEqual(tab['totais']['total'], 3)

    def test_filtro_clinica_e_impressao(self):
        rel = totalizacao_pratos_dietas(
            date.today(), filtros=['CLINICA MEDICA B'], horarios=['almoco'],
        )
        self.assertEqual(rel['blocos'][0]['pacientes'], 2)
        self.assertEqual(len(rel['blocos'][0]['tabelas']), 2)
        with self.app.test_request_context():
            html = render_template('nutricao_totalizacao_alimentos_print.html', r=rel)
        self.assertIn('cols-inteiras', html)
        self.assertIn('CLINICA MEDICA B', html)
        self.assertIn('2 paciente(s) na refeição', html)


if __name__ == '__main__':
    unittest.main()
