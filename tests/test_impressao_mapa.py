#!/usr/bin/env python3
"""Impressão do mapa da nutrição: totais de dietas e refeições no período."""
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
from nutricao_service import gerar_impressao_mapa  # noqa: E402


class ImpressaoMapaTest(unittest.TestCase):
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
            nome='Ana Teste',
            clinica='3º CM + VASCULAR',
            leito='01',
            prontuario='100',
            idade=40,
            diagnostico='ISOLAMENTO contato',
            dieta='BRANDA COM SAL',
            observacoes='jejum à noite',
            adm=hoje - timedelta(days=2),
            fl_desjejum=True,
            fl_colacao=False,
            fl_almoco=True,
            fl_merenda=True,
            fl_jantar=True,
            fl_ceia=False,
            ativo=True,
        ))
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje,
            nome='Bruno Teste',
            clinica='ONCO',
            leito='02',
            dieta='LIQUIDA SEM SAL',
            fl_desjejum=True,
            fl_almoco=True,
            fl_jantar=False,
            ativo=True,
        ))
        db.session.commit()

    def test_totais_e_isolamento(self):
        rel = gerar_impressao_mapa(date.today(), date.today(), clinica_nome='3º CM + VASCULAR')
        self.assertEqual(rel['total_dietas'], 1)
        self.assertEqual(rel['totais_refeicao']['desjejum'], 1)
        self.assertEqual(rel['totais_refeicao']['almoco'], 1)
        self.assertEqual(rel['totais_refeicao']['ceia'], 0)
        self.assertEqual(rel['linhas'][0]['d'], 'X')
        self.assertEqual(rel['linhas'][0]['c'], '')
        self.assertEqual(rel['linhas'][0]['isolamento'], 'X')
        self.assertEqual(rel['soma_dietas'][0]['qtd'], 1)

    def test_todas_clinicas(self):
        rel = gerar_impressao_mapa(date.today(), date.today())
        self.assertEqual(rel['total_dietas'], 2)
        self.assertEqual(rel['totais_refeicao']['desjejum'], 2)
        self.assertEqual(rel['totais_refeicao']['jantar'], 1)
    def _cadastro_com_nutricionista(self):
        from models import Usuario
        from models_nutricao import NutClinica, NutEnfermaria, NutLeito, NutGrupoClinica
        db.session.query(NutLeito).delete()
        NutGrupoClinica.query.delete()
        NutClinica.query.delete()
        NutEnfermaria.query.delete()
        Usuario.query.filter(Usuario.email.like('%@teste-mapa')).delete(synchronize_session=False)
        db.session.commit()
        nutri = Usuario(nome='CAMILA DIAS', email='camila@teste-mapa', usuario='camila.mapa',
                        senha='x', setor_nutricao='Nutricionista Clínica', ativo=True)
        db.session.add(nutri)
        db.session.flush()
        vasc = NutClinica(nome='3º CM + VASCULAR', ativo=True, nutricionista_id=nutri.id)
        onco = NutClinica(nome='ONCO', ativo=True)
        enf = NutEnfermaria(nome='233', ativo=True)
        db.session.add_all([vasc, onco, enf])
        db.session.flush()
        vasc.enfermarias.append(enf)
        for n in (1, 2, 3):
            db.session.add(NutLeito(enfermaria_id=enf.id, numero=n, nome=str(n).zfill(2), ativo=True))
        NutMapaRefeicao.query.filter_by(nome='Ana Teste').update({'enfermaria': '233'})
        db.session.commit()
        return nutri

    def test_filtro_por_nutricionista_e_leitos_vagos(self):
        from nutricao_service import list_nutricionistas
        nutri = self._cadastro_com_nutricionista()
        self.assertIn(nutri.id, [n['id'] for n in list_nutricionistas()])
        rel = gerar_impressao_mapa(date.today(), date.today(), nutricionista_id=nutri.id)
        self.assertEqual(rel['nutricionista'], 'CAMILA DIAS')
        self.assertEqual([l['nome'] for l in rel['linhas']], ['Ana Teste'])
        self.assertEqual(len(rel['grupos']), 1)
        g = rel['grupos'][0]
        self.assertEqual(g['setor'], '3º CM + VASCULAR-233')
        self.assertEqual([l['leito'] for l in g['linhas']], ['01', '02', '03'])
        self.assertEqual([l['vago'] for l in g['linhas']], [False, True, True])
        self.assertEqual(g['totais']['desjejum'], 1)

    def test_nutricionista_sem_clinica_nao_lista_ninguem(self):
        from models import Usuario
        self._cadastro_com_nutricionista()
        outra = Usuario(nome='SEM CLINICA', email='sem@teste-mapa', usuario='sem.mapa',
                        senha='x', setor_nutricao='Nutricionista UAN', ativo=True)
        db.session.add(outra)
        db.session.commit()
        rel = gerar_impressao_mapa(date.today(), date.today(), nutricionista_id=outra.id)
        self.assertEqual(rel['linhas'], [])
        self.assertEqual(rel['grupos'], [])


if __name__ == '__main__':
    unittest.main()
