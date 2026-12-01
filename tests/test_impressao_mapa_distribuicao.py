#!/usr/bin/env python3
"""Impressão do mapa de distribuição: clínica, período e tipo de refeição."""
import os
import sys
import unittest
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import NutMapaRefeicao  # noqa: E402
from nutricao_service import (  # noqa: E402
    gerar_impressao_mapa_distribuicao,
    tipo_refeicao_para_meal,
)


class ImpressaoMapaDistribuicaoTest(unittest.TestCase):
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
        db.session.commit()
        hoje = date.today()
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje,
            nome='Ana Dist',
            clinica='3º CM + VASCULAR',
            leito='01',
            prontuario='100',
            dieta='BRANDA COM SAL',
            observacoes='jejum',
            adm=hoje - timedelta(days=2),
            fl_desjejum=True,
            fl_colacao=False,
            fl_almoco=True,
            fl_merenda=False,
            fl_jantar=False,
            fl_ceia=False,
            ativo=True,
        ))
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje,
            nome='Bruno Dist',
            clinica='ONCO',
            leito='02',
            prontuario='200',
            dieta='LIQUIDA SEM SAL',
            observacoes='',
            fl_desjejum=True,
            fl_almoco=False,
            fl_jantar=True,
            ativo=True,
        ))
        db.session.commit()

    def test_tipo_refeicao_para_meal(self):
        self.assertEqual(tipo_refeicao_para_meal('ALM'), 'almoco')
        self.assertEqual(tipo_refeicao_para_meal('Almoço'), 'almoco')
        self.assertEqual(tipo_refeicao_para_meal('almoco'), 'almoco')

    def test_filtra_almoco_e_agrupa_clinica(self):
        rel = gerar_impressao_mapa_distribuicao(
            date.today(), date.today(), tipo_refeicao='almoco',
        )
        self.assertEqual(rel['titulo'], 'MAPA DISTRIBUIÇÃO')
        self.assertEqual(rel['tipo_label'], 'ALMOÇO')
        self.assertEqual(rel['total'], 1)
        self.assertEqual(len(rel['grupos']), 1)
        self.assertEqual(rel['grupos'][0]['clinica'], '3º CM + VASCULAR')
        linha = rel['grupos'][0]['linhas'][0]
        self.assertEqual(linha['nome'], 'Ana Dist')
        self.assertEqual(linha['prontuario'], '100')
        self.assertEqual(linha['leito'], '01')
        self.assertEqual(linha['dieta'], 'BRANDA COM SAL')
        self.assertEqual(linha['obs'], 'jejum')

    def test_filtro_clinica_e_desjejum(self):
        rel = gerar_impressao_mapa_distribuicao(
            date.today(),
            date.today(),
            clinica_nomes=['ONCO'],
            tipo_refeicao='DESJ',
        )
        self.assertEqual(rel['total'], 1)
        self.assertEqual(rel['grupos'][0]['linhas'][0]['nome'], 'Bruno Dist')
        self.assertEqual(rel['tipo'], 'desjejum')


class DistribuicaoLeitosTest(unittest.TestCase):
    """Copeira e produção: grade de leitos, com vagos."""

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
        from models_nutricao import NutClinica, NutEnfermaria, NutLeito, NutGrupoClinica
        db.session.query(NutMapaRefeicao).delete()
        db.session.query(NutLeito).delete()
        NutGrupoClinica.query.delete()
        NutClinica.query.delete()
        NutEnfermaria.query.delete()
        db.session.commit()
        cli = NutClinica(nome='CARDIOLOGIA', ativo=True)
        enf = NutEnfermaria(nome='134', ativo=True)
        db.session.add_all([cli, enf])
        db.session.flush()
        cli.enfermarias.append(enf)
        for n in (1, 2, 3):
            db.session.add(NutLeito(enfermaria_id=enf.id, numero=n, nome=str(n).zfill(2), ativo=True))
        hoje = date.today()
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje, nome='Lucas Leito', clinica='CARDIOLOGIA', enfermaria='134',
            leito='01', prontuario='8453723', dieta='BRANDA HIOS', observacoes='S/ SAL',
            fl_desjejum=True, fl_almoco=False, data_saida=hoje, ativo=True,
        ))
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje, nome='Maria Leito', clinica='CARDIOLOGIA', enfermaria='134',
            leito='03', prontuario='1740689', dieta='PASTOSA', fl_desjejum=False, ativo=True,
        ))
        db.session.commit()

    def test_copeira_lista_todos_os_leitos(self):
        from nutricao_service import gerar_impressao_distribuicao_leitos
        rel = gerar_impressao_distribuicao_leitos(date.today(), modelo='copeira')
        self.assertEqual(rel['titulo'], 'MAPA DE DISTRIBUIÇÃO')
        self.assertEqual(len(rel['grupos']), 1)
        g = rel['grupos'][0]
        self.assertEqual(g['setor'], 'CARDIOLOGIA-134')
        self.assertEqual([l['leito'] for l in g['linhas']], ['01', '02', '03'])
        self.assertTrue(g['linhas'][1]['vago'])
        self.assertEqual(g['linhas'][0]['prontuario'], '8453723')
        self.assertEqual(g['linhas'][0]['obs'], 'S/ SAL')
        self.assertTrue(g['linhas'][0]['saida'])
        self.assertEqual(rel['total_ocupados'], 2)

    def test_producao_marca_quem_recebe_a_refeicao(self):
        from nutricao_service import gerar_impressao_distribuicao_leitos
        rel = gerar_impressao_distribuicao_leitos(
            date.today(), clinica_nomes=['CARDIOLOGIA'], tipo_refeicao='DESJ', modelo='producao',
        )
        self.assertEqual(rel['tipo_label'], 'Desjejum')
        g = rel['grupos'][0]
        self.assertEqual([l['recebe'] for l in g['linhas']], [True, False, False])
        self.assertEqual(rel['total_recebem'], 1)

    def test_template_imprime_os_dois_modelos(self):
        from flask import render_template
        from nutricao_service import gerar_impressao_distribuicao_leitos
        for modelo, esperado in (('copeira', 'Lucas Leito'), ('producao', 'N.C.')):
            with self.app.test_request_context():
                html = render_template(
                    'nutricao_impressao_distribuicao_leitos_print.html',
                    r=gerar_impressao_distribuicao_leitos(date.today(), modelo=modelo),
                    active_page='impressao_mapa_distribuicao',
                )
            self.assertIn(esperado, html)
            self.assertIn('São Geraldo', html)


if __name__ == '__main__':
    unittest.main()
