#!/usr/bin/env python3
"""Dietas por clínica e consumo com ou sem substituição."""
import json
import os
import sys
import unittest
from datetime import date
from unittest.mock import patch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from flask import render_template  # noqa: E402
from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import NutMapaRefeicao  # noqa: E402
from nutricao_service import (  # noqa: E402
    totalizacao_consumo_alimentos,
    totalizacao_dietas_refeicoes,
    totalizacao_substituicao_alimentos,
)


class TotalizacaoConsumoDietasTest(unittest.TestCase):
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
        ]
        for i, (nome, clinica, dieta, desj, alm) in enumerate(pacientes):
            linha = NutMapaRefeicao(
                data_refeicao=hoje, nome=nome, clinica=clinica, leito=str(i + 1),
                dieta=dieta, fl_desjejum=desj, fl_almoco=alm, ativo=True,
            )
            if nome == 'Ana':
                linha.substituicoes = json.dumps({
                    'almoco': {'pares': [{'remover': 'FEIJAO', 'adicionar': 'SOPA'}]},
                })
            db.session.add(linha)
        db.session.commit()

    def test_dietas_refeicoes_por_clinica(self):
        rel = totalizacao_dietas_refeicoes(
            date.today(), horarios=['desjejum', 'almoco'],
        )
        self.assertEqual(rel['titulo'], 'TOTALIZAÇÃO DE DIETAS E REFEIÇÕES')
        self.assertEqual([b['meal'] for b in rel['blocos']], ['desjejum', 'almoco'])
        desj = rel['blocos'][0]['tabelas'][0]
        self.assertEqual(
            [c['label'] for c in desj['colunas']],
            ['CIRURGIA GERAL A', 'CLINICA MEDICA B'],
        )
        branda = next(r for r in desj['linhas'] if r['nome'] == 'BRANDA')
        self.assertEqual((branda['c0'], branda['c1'], branda['total']), (2, 0, 2))
        with self.app.test_request_context():
            html = render_template('nutricao_totalizacao_alimentos_print.html', r=rel)
        self.assertIn('CIRURGIA GERAL A', html)
        self.assertIn('DIETA', html)
        self.assertIn('3 paciente(s) na refeição', html)

    def test_consumo_com_e_sem_substituicao(self):
        with patch('nutricao_service._pratos_padrao', return_value=['ARROZ', 'FEIJAO']):
            com = totalizacao_consumo_alimentos(
                date.today(), horarios=['almoco'], com_substituicao=True,
            )
            sem = totalizacao_consumo_alimentos(
                date.today(), horarios=['almoco'], com_substituicao=False,
            )
        com_tab = {r['nome']: r for r in com['blocos'][0]['tabelas'][0]['linhas']}
        sem_tab = {r['nome']: r for r in sem['blocos'][0]['tabelas'][0]['linhas']}
        # Ana (cirurgia) troca feijão por sopa. Caio (clínica) segue o cardápio.
        self.assertEqual(com_tab['SOPA']['c0'], 1)
        self.assertFalse(com_tab.get('FEIJAO', {}).get('c0'))
        self.assertEqual(com_tab['FEIJAO']['c1'], 1)
        self.assertEqual(sem_tab['FEIJAO']['c0'], 1)
        self.assertNotIn('SOPA', sem_tab)
        self.assertEqual(com['titulo'], 'TOTALIZAÇÃO DO CONSUMO')
        self.assertEqual(sem['titulo'], 'TOTALIZAÇÃO DO CONSUMO (SEM SUBSTITUIÇÃO)')
        self.assertEqual(
            [c['label'] for c in com['blocos'][0]['tabelas'][0]['colunas']],
            ['CIRURGIA GERAL A', 'CLINICA MEDICA B'],
        )

    def test_substituicao_so_trocas(self):
        rel = totalizacao_substituicao_alimentos(date.today(), horarios=['almoco'])
        self.assertEqual(rel['titulo'], 'TOTALIZAÇÃO DO CONSUMO (COM SUBSTITUIÇÃO)')
        self.assertEqual(rel['modo'], 'substituicao')
        incluidos = rel['blocos'][0]['tabelas'][0]['linhas']
        self.assertEqual([r['nome'] for r in incluidos], ['SOPA'])
        self.assertEqual(rel['blocos'][0]['trocas'], 1)
