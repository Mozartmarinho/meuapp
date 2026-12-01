#!/usr/bin/env python3
"""Análise, evolução e totalização direta ligadas ao paciente e à clínica."""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import NutClinica, NutMapaRefeicao, NutPaciente  # noqa: E402
from nutricao_clinico import (  # noqa: E402
    calcular_avaliacao, classificar_imc_nrs, listar_evolucoes, listar_totalizacao_direta,
    salvar_avaliacao, salvar_evolucao, salvar_totalizacao_direta,
)


class NutricaoClinicoTest(unittest.TestCase):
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
        db.session.query(NutPaciente).delete()
        db.session.query(NutClinica).delete()
        from models_nutricao import NutAvaliacaoNutricional, NutEvolucaoPaciente, NutTotalizacaoDireta
        db.session.query(NutAvaliacaoNutricional).delete()
        db.session.query(NutEvolucaoPaciente).delete()
        db.session.query(NutTotalizacaoDireta).delete()
        db.session.commit()

    def test_calculos_harris_benedict(self):
        calc = calcular_avaliacao({
            'peso_atual': 70,
            'estatura_cm': 170,
            'peso_habitual': 80,
            'sexo': 'M',
            'idade': 40,
            'fator_atividade': 1.2,
            'fator_injuria': 1,
            'fator_termico': 1,
            'prega_biceps': 10,
            'prega_triceps': 12,
            'prega_subescapular': 14,
            'prega_suprailiaca': 16,
            'circ_braco': 30,
        })
        self.assertEqual(calc['imc'], 24.22)
        self.assertEqual(calc['imc_nrs']['nivel'], 'ausente')
        self.assertEqual(calc['peso_teorico'], 63.6)
        self.assertEqual(calc['perda_peso'], 12.5)
        self.assertEqual(calc['geb'], 1609.4)
        self.assertEqual(calc['get'], 1931.3)
        self.assertEqual(calc['get_kg'], 27.6)
        self.assertEqual(calc['gordura'], 13.7)
        self.assertEqual(calc['cmb'], 26.2)

    def test_classificacao_imc_nrs_2002(self):
        self.assertIsNone(classificar_imc_nrs(None))
        self.assertEqual(classificar_imc_nrs(17.9)['nivel'], 'grave')
        self.assertEqual(classificar_imc_nrs(17.9)['pontos'], 3)
        self.assertEqual(classificar_imc_nrs(18.5)['nivel'], 'moderado')
        self.assertEqual(classificar_imc_nrs(20.4)['pontos'], 2)
        self.assertEqual(classificar_imc_nrs(20.5)['triagem_inicial'], 'nao')
        calc = calcular_avaliacao({'peso_atual': 50, 'estatura_cm': 170})
        self.assertEqual(calc['imc_nrs']['nivel'], 'grave')

    def test_avaliacao_atualiza_peso_do_paciente(self):
        pac = NutPaciente(nome='Ana', sexo='F', peso_kg=60, altura_cm=160, ativo=True)
        db.session.add(pac)
        db.session.flush()
        linha = NutMapaRefeicao(
            data_refeicao=date.today(), paciente_id=pac.id, nome='Ana',
            leito='01', clinica='CTI', dieta='BRANDA', idade=30, ativo=True,
        )
        db.session.add(linha)
        db.session.commit()
        ctx = {'paciente_id': pac.id, 'mapa_id': linha.id, 'dieta': 'BRANDA'}
        salvar_avaliacao({'peso_atual': 58.5, 'estatura_cm': 161, 'sexo': 'F', 'idade': 30}, date.today(), ctx)
        db.session.refresh(pac)
        self.assertEqual(pac.peso_kg, 58.5)
        self.assertEqual(pac.altura_cm, 161)

    def test_campos_novos_sao_gravados_e_lidos(self):
        from models_nutricao import NutAvaliacaoNutricional
        from nutricao_clinico import avaliacao_dict
        pac = NutPaciente(nome='Bia', sexo='F', ativo=True)
        db.session.add(pac)
        db.session.commit()
        ctx = {'paciente_id': pac.id, 'mapa_id': None, 'dieta': '', 'sexo': 'F', 'idade': 50}
        row = salvar_avaliacao({
            'peso_atual': '60', 'estatura_cm': '160', 'temperatura': '38,5',
            'periodo_perda_meses': '3', 'ptn_g_kg': '1,2', 'edema': True, 'ascite': False,
            'fator_termico': '',
        }, date.today(), ctx)
        self.assertIsInstance(row, NutAvaliacaoNutricional)
        dados = avaliacao_dict(row, ctx)
        self.assertEqual(dados['temperatura'], 38.5)
        self.assertEqual(dados['periodo_perda_meses'], 3)
        self.assertEqual(dados['ptn_g_kg'], 1.2)
        self.assertTrue(dados['edema'])
        self.assertFalse(dados['ascite'])
        self.assertEqual(dados['calculo']['ptn_g_dia'], 72.0)
        self.assertTrue(any('edema' in a['texto'] for a in dados['calculo']['alertas']))

    def test_fator_termico_digitado_continua_valendo(self):
        base = {'peso_atual': 70, 'estatura_cm': 170, 'sexo': 'M', 'idade': 40}
        sem_temp = calcular_avaliacao(dict(base, fator_termico=1))
        com_temp_e_fator = calcular_avaliacao(dict(base, fator_termico=1, temperatura=39))
        self.assertEqual(sem_temp['get'], com_temp_e_fator['get'])
        so_temp = calcular_avaliacao(dict(base, fator_termico='', temperatura=38))
        self.assertEqual(so_temp['fator_termico_usado'], 1.13)

    def test_parametros_do_cliente(self):
        from nutricao_clinico import parametros_analise, salvar_parametros_analise
        salvar_parametros_analise({'panturrilha_min_cm': 33})
        self.assertEqual(parametros_analise()['panturrilha_min_cm'], 33)
        calc = calcular_avaliacao({'circ_panturrilha': 32}, None, parametros_analise())
        self.assertTrue(any('Panturrilha' in a['texto'] for a in calc['alertas']))
        salvar_parametros_analise({})
        self.assertEqual(parametros_analise()['panturrilha_min_cm'], 31)

    def test_impressoes_renderizam(self):
        from nutricao_clinico import contexto_paciente, mapa_cozinha
        from flask import render_template
        pac = NutPaciente(nome='Caio', sexo='M', ativo=True)
        db.session.add(pac)
        db.session.flush()
        linha = NutMapaRefeicao(
            data_refeicao=date.today(), paciente_id=pac.id, nome='Caio',
            leito='07', clinica='CTI', dieta='LIQUIDA', idade=72, ativo=True, fl_almoco=True,
        )
        db.session.add(linha)
        db.session.commit()
        ctx = contexto_paciente(linha.id)
        salvar_avaliacao({'peso_atual': 70, 'estatura_cm': 170, 'volume_pct': 80}, date.today(), ctx)
        grupos = mapa_cozinha(date.today())
        self.assertEqual(grupos[0]['clinica'], 'CTI')
        self.assertEqual(grupos[0]['linhas'][0]['volume_pct'], 80)
        self.assertEqual(grupos[0]['linhas'][0]['refeicoes'], 'A')
        from nutricao_clinico import avaliacao_dict, buscar_avaliacao, parametros_analise, LABORATORIO
        aval = avaliacao_dict(buscar_avaliacao(pac.id, linha.id, date.today()), ctx)
        with self.app.test_request_context():
            html = render_template(
                'nutricao_analise_relatorio_print.html', ctx=ctx, aval=aval,
                data_ref=date.today(), parametros=parametros_analise(), laboratorio=LABORATORIO,
            )
            self.assertIn('Caio', html)
            self.assertIn('24,2 kg/m²', html)
            self.assertIn('Eutrofia (idoso)', html)
            self.assertIn('Nutricionista responsável', html)
            cozinha = render_template('nutricao_mapa_cozinha_print.html', grupos=grupos, data_ref=date.today(), clinica='')
            self.assertIn('LIQUIDA', cozinha)
            self.assertIn('80%', cozinha)

    def test_rotas_da_analise(self):
        pac = NutPaciente(nome='Duda', sexo='F', ativo=True)
        db.session.add(pac)
        db.session.flush()
        linha = NutMapaRefeicao(
            data_refeicao=date.today(), paciente_id=pac.id, nome='Duda',
            leito='03', clinica='CTI', dieta='DIETA SEM CADASTRO', idade=45, ativo=True,
        )
        db.session.add(linha)
        db.session.commit()
        client = self.app.test_client()
        hoje = date.today().isoformat()
        pagina = client.get(f'/nutricao/analise-nutricional?data={hoje}&mapa_id={linha.id}')
        self.assertEqual(pagina.status_code, 200, pagina.get_data(as_text=True)[:500])
        html = pagina.get_data(as_text=True)
        self.assertIn('id="temperatura"', html)
        self.assertIn('Parâmetros dos cálculos', html)
        r = client.post(f'/nutricao/api/analise-nutricional/calcular?mapa_id={linha.id}&data={hoje}', json={
            'peso_atual': '', 'estatura_cm': '', 'temperatura': '38',
        })
        j = r.get_json()
        self.assertTrue(j['ok'])
        self.assertIsNone(j['calculo']['imc'])
        self.assertIsNone(j['macros'])
        self.assertEqual(j['calculo']['fator_termico_sugerido'], 1.13)
        rel = client.get(f'/nutricao/analise-nutricional/relatorio?data={hoje}&mapa_id={linha.id}')
        self.assertEqual(rel.status_code, 200)
        self.assertIn('Não há avaliação salva', rel.get_data(as_text=True))
        coz = client.get(f'/nutricao/analise-nutricional/mapa-cozinha?data={hoje}&clinica=CTI')
        self.assertEqual(coz.status_code, 200)
        self.assertIn('DIETA SEM CADASTRO', coz.get_data(as_text=True))
        cfg = client.put('/nutricao/api/config-analise', json={'proteina_g_kg': {'min': 1, 'max': 1.8}})
        self.assertTrue(cfg.get_json()['ok'])
        self.assertEqual(cfg.get_json()['parametros']['proteina_g_kg']['max'], 1.8)
        client.put('/nutricao/api/config-analise', json={})

    def test_evolucao_ligada_ao_paciente(self):
        ctx = {'paciente_id': None, 'mapa_id': None, 'dieta': 'ENTERAL', 'clinica': 'CTI', 'leito': '04'}
        pac = NutPaciente(nome='Nathan', sexo='M', ativo=True)
        db.session.add(pac)
        db.session.commit()
        ctx['paciente_id'] = pac.id
        salvar_evolucao({'tipo': 'tne', 'alteracoes': 'estável', 'conduta': 'manter'}, date.today(), ctx)
        itens = listar_evolucoes(pac.id)
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]['tipo'], 'tne')
        self.assertEqual(itens[0]['conduta'], 'manter')
        self.assertEqual(itens[0]['clinica'], 'CTI')

    def test_totalizacao_direta_soma_refeicao(self):
        cli = NutClinica(nome='CETIP-200', ativo=True)
        db.session.add(cli)
        db.session.commit()
        salvar_totalizacao_direta({
            'clinica': 'CETIP-200', 'clinica_id': cli.id, 'tipo': 'dieta',
            'item': 'BRANDA', 'quantidades': {'almoco': 4, 'jantar': 3},
        }, date.today())
        salvar_totalizacao_direta({
            'clinica': 'CETIP-200', 'tipo': 'dieta', 'dieta': 'BRANDA',
            'horario': 'Almoço', 'quantidade': 6,
        }, date.today())
        linhas = listar_totalizacao_direta(date.today(), 'CETIP-200')
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0]['quantidades']['almoco'], 6)
        self.assertEqual(linhas[0]['quantidades']['jantar'], 3)
        self.assertEqual(linhas[0]['total'], 9)
        self.assertEqual(linhas[0]['clinica_id'], cli.id)


if __name__ == '__main__':
    unittest.main()
