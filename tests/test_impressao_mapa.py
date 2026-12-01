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
    def _nutricionista(self, nome, setor, login):
        from models import Usuario
        from password_utils import generate_password_hash
        Usuario.query.filter_by(usuario=login).delete()
        u = Usuario(nome=nome, email=f'{login}@teste-mapa', usuario=login,
                    senha=generate_password_hash('x'), setor_nutricao=setor,
                    ativo=True, is_master=True, tipo='admin')
        db.session.add(u)
        db.session.commit()
        return u

    def _limpa_auditoria(self):
        from models_audit import AuditLog
        AuditLog.query.delete()
        db.session.commit()

    def test_lista_so_nutricionista_clinica(self):
        from nutricao_service import list_nutricionistas
        clin = self._nutricionista('CAMILA DIAS', 'Nutricionista Clinica', 'camila.mapa')
        uan = self._nutricionista('UAN TESTE', 'Nutricionista UAN', 'uan.mapa')
        ids = [n['id'] for n in list_nutricionistas()]
        self.assertIn(clin.id, ids)
        self.assertNotIn(uan.id, ids)

    def test_filtro_traz_paciente_alterado_pelo_nutricionista(self):
        self._limpa_auditoria()
        nutri = self._nutricionista('CAMILA DIAS', 'Nutricionista Clínica', 'camila.mapa')
        ana = NutMapaRefeicao.query.filter_by(nome='Ana Teste').first()
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess['user_id'] = nutri.id
            sess['user_name'] = nutri.nome
        resp = client.put(f'/nutricao/api/mapa/{ana.id}', json={'observacoes': 'jejum à noite'})
        self.assertLess(resp.status_code, 400)

        rel = gerar_impressao_mapa(date.today(), date.today(), nutricionista_id=nutri.id)
        self.assertEqual(rel['nutricionista'], 'CAMILA DIAS')
        self.assertEqual([l['nome'] for l in rel['linhas']], ['Ana Teste'])
        self.assertTrue(all(not l['vago'] for g in rel['grupos'] for l in g['linhas']))

    def test_evolucao_conta_e_atendimento_antigo_nao(self):
        from datetime import datetime
        from models_audit import AuditLog
        self._limpa_auditoria()
        nutri = self._nutricionista('CAMILA DIAS', 'Nutricionista Clínica', 'camila.mapa')
        ana = NutMapaRefeicao.query.filter_by(nome='Ana Teste').first()
        bruno = NutMapaRefeicao.query.filter_by(nome='Bruno Teste').first()
        db.session.add_all([
            AuditLog(data_hora=datetime.utcnow(), usuario_id=nutri.id, modulo='nutricao',
                     acao='criar', entidade='mapa', entidade_id=str(bruno.id),
                     caminho='/nutricao/api/evolucao', metodo='POST', sucesso=True),
            # antes da admissão da Ana (internação anterior): não conta
            AuditLog(data_hora=datetime.utcnow() - timedelta(days=20), usuario_id=nutri.id,
                     modulo='nutricao', acao='editar', entidade='mapa', entidade_id=str(ana.id),
                     caminho=f'/nutricao/api/mapa/{ana.id}', metodo='PUT', sucesso=True),
        ])
        db.session.commit()
        rel = gerar_impressao_mapa(date.today(), date.today(), nutricionista_id=nutri.id)
        self.assertEqual([l['nome'] for l in rel['linhas']], ['Bruno Teste'])

    def test_nutricionista_sem_atendimento_nao_lista_ninguem(self):
        self._limpa_auditoria()
        nutri = self._nutricionista('SEM ATEND', 'Nutricionista Clínica', 'sem.mapa')
        rel = gerar_impressao_mapa(date.today(), date.today(), nutricionista_id=nutri.id)
        self.assertEqual(rel['linhas'], [])
        self.assertEqual(rel['grupos'], [])

if __name__ == '__main__':
    unittest.main()
