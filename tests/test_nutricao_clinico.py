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

    def test_calculos_mifflin_por_padrao(self):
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
        self.assertEqual(calc['geb'], 1568)
        self.assertEqual(calc['get'], 1882)
        self.assertEqual(calc['get_kg'], 26.9)
        self.assertEqual(calc['gordura'], 25.1)
        self.assertEqual(calc['cmb'], 26.2)
        self.assertEqual(calc['campos']['geb']['origem'], 'auto')
        hb = calcular_avaliacao({'peso_atual': 70, 'estatura_cm': 170, 'sexo': 'M', 'idade': 40},
                                None, {'geb_formula': 'harris-benedict'})
        self.assertEqual(hb['geb'], 1609)

    def test_classificacao_imc_nrs_2002(self):
        self.assertIsNone(classificar_imc_nrs(None))
        self.assertEqual(classificar_imc_nrs(17.9)['nivel'], 'grave')
        self.assertEqual(classificar_imc_nrs(17.9)['pontos'], 3)
        self.assertEqual(classificar_imc_nrs(18.5)['nivel'], 'moderado')
        self.assertEqual(classificar_imc_nrs(20.4)['pontos'], 2)
        self.assertEqual(classificar_imc_nrs(20.5)['triagem_inicial'], 'nao')
        self.assertIn('triagem positiva', classificar_imc_nrs(20.4)['texto'])
        self.assertIn('Perda de peso calculada: 9,1%', classificar_imc_nrs(22, 9.1)['texto'])
        self.assertNotIn('Perda', classificar_imc_nrs(22, -2)['texto'])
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
        # Edema sem peso habitual: peso teórico (22 × 1,6² = 56,3) × 1,2 g/kg digitado.
        self.assertEqual(dados['calculo']['peso_calculado'], 56.3)
        self.assertEqual(dados['calculo']['ptn_g_dia'], 67.6)
        self.assertIn('ptn_g_kg', dados['manuais'])
        self.assertTrue(any('edema' in a['texto'] for a in dados['calculo']['alertas']))

    def test_fator_termico_digitado_continua_valendo(self):
        base = {'peso_atual': 70, 'estatura_cm': 170, 'sexo': 'M', 'idade': 40}
        sem_temp = calcular_avaliacao(dict(base, fator_termico=1))
        com_temp_e_fator = calcular_avaliacao(dict(base, fator_termico=1, temperatura=39))
        self.assertEqual(sem_temp['get'], com_temp_e_fator['get'])
        so_temp = calcular_avaliacao(dict(base, fator_termico='', temperatura=38))
        self.assertEqual(so_temp['fator_termico_usado'], 1.13)

    def test_nrs_manuais_e_sexo_gravados(self):
        from nutricao_clinico import avaliacao_dict
        pac = NutPaciente(nome='Eva', ativo=True)
        db.session.add(pac)
        db.session.commit()
        ctx = {'paciente_id': pac.id, 'mapa_id': None, 'dieta': '', 'sexo': '', 'idade': None}
        row = salvar_avaliacao({
            'peso_atual': 60, 'estatura_cm': 164, 'sexo': 'F', 'idade': '89', 'nrs': '4',
            'fator_termico': '1,1', 'temperatura': 39, 'manuais': ['fator_termico'],
        }, date.today(), ctx)
        db.session.refresh(pac)
        self.assertEqual(pac.sexo, 'F')
        dados = avaliacao_dict(row, dict(ctx, sexo='F'))
        self.assertEqual(dados['nrs'], 4)
        self.assertEqual(dados['calculo']['nrs']['nivel'], 'alerta')
        self.assertEqual(dados['idade'], 89)
        self.assertEqual(dados['manuais'], ['fator_termico'])
        self.assertEqual(dados['calculo']['fator_termico'], 1.1)
        self.assertEqual(dados['calculo']['campos']['fator_termico']['origem'], 'manual')

    def test_salvar_com_sexo_escolhido_na_tela_ja_calcula_geb(self):
        pac = NutPaciente(nome='Gil', ativo=True)
        db.session.add(pac)
        db.session.flush()
        linha = NutMapaRefeicao(data_refeicao=date.today(), paciente_id=pac.id, nome='Gil',
                                leito='05', clinica='CTI', dieta='X', ativo=True)
        db.session.add(linha)
        db.session.commit()
        r = self.app.test_client().post('/nutricao/api/analise-nutricional', json={
            'mapa_id': linha.id, 'data': date.today().isoformat(), 'sexo': 'M', 'idade': '50',
            'peso_atual': '100', 'estatura_cm': '170', 'manuais': [],
        })
        calc = r.get_json()['avaliacao']['calculo']
        self.assertEqual(calc['geb'], 1545)
        self.assertEqual(calc['get'], 1854)
        pagina = self.app.test_client().get(f'/nutricao/analise-nutricional?data={date.today().isoformat()}&mapa_id={linha.id}')
        html = pagina.get_data(as_text=True)
        self.assertNotIn('id="asg"', html)
        self.assertIn('id="nrs"', html)
        self.assertEqual(html.count('class="clin-recolher"'), 2)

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
            self.assertIn('24,22 kg/m²', html)
            self.assertIn('NRS 2002', html)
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
        self.assertIn('Etiqueta do valor calórico', html)
        self.assertIn('id="valorCalorico"', html)
        self.assertNotIn('id="macro_vet" readonly', html)
        eti = client.get(
            f'/nutricao/analise-nutricional/etiqueta-calorica?data={hoje}&mapa_id={linha.id}&vet=1500,5'
        )
        self.assertEqual(eti.status_code, 200)
        etiqueta = eti.get_data(as_text=True)
        self.assertIn('Duda', etiqueta)
        self.assertIn('1500,5 kcal', etiqueta)
        self.assertIn('DIETA SEM CADASTRO', etiqueta)
        self.assertNotIn('%VD', etiqueta)
        self.assertNotIn('Carboidratos', etiqueta)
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

    def test_valor_calorico_editado_fica_salvo(self):
        from nutricao_clinico import avaliacao_dict
        pac = NutPaciente(nome='Lia', sexo='F', ativo=True)
        db.session.add(pac)
        db.session.commit()
        ctx = {'paciente_id': pac.id, 'mapa_id': None, 'dieta': '', 'sexo': 'F', 'idade': 40}
        row = salvar_avaliacao({
            'peso_atual': 60, 'estatura_cm': 160, 'sexo': 'F', 'idade': 40,
            'macro_vet': '1500,5', 'macro_hc': '180', 'macro_lip': '', 'macro_ptn': '',
            'manuais': ['macro_vet', 'macro_hc'],
        }, date.today(), ctx)
        dados = avaliacao_dict(row, ctx)
        self.assertEqual(dados['calculo']['macro_vet'], 1500.5)
        self.assertEqual(dados['calculo']['campos']['macro_vet']['origem'], 'manual')
        self.assertEqual(dados['calculo']['macro_hc'], 180)
        self.assertIn('macro_vet', dados['manuais'])
        self.assertNotIn('macro_lip', dados['manuais'])
        self.assertEqual(dados['calculo']['vet_get']['kcal'], 1500.5 - dados['calculo']['get'])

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

    def test_macros_da_dieta_somam_gramatura_do_cardapio(self):
        from models_nutricao import NutAlimento, NutCardapio, NutDieta, NutTabelaNutrientes
        from nutricao_clinico import macros_da_dieta
        from nutricao_service import invalidar_cache_cardapios

        tabela = NutTabelaNutrientes(nome='Tabela gramatura', ativo=True)
        db.session.add(tabela)
        db.session.flush()
        db.session.add(NutAlimento(
            tabela_id=tabela.id, nome='ARROZ', ativo=True,
            cal_total=100, qtd_carboidratos=20, qtd_gordura=1, qtd_proteina=3,
        ))
        db.session.add(NutAlimento(
            tabela_id=tabela.id, nome='FEIJAO', ativo=True,
            cal_total=50, qtd_carboidratos=10, qtd_gordura=1, qtd_proteina=4,
        ))
        db.session.add(NutAlimento(
            tabela_id=tabela.id, nome='SOPA TESTE', ativo=True,
            cal_total=80, qtd_carboidratos=8, qtd_gordura=2, qtd_proteina=4,
        ))
        dieta = NutDieta(nome='BRANDA GRAMATURA', categoria='basica', ativo=True)
        db.session.add(dieta)
        db.session.flush()
        card = NutCardapio(
            tipo='grandes', dieta=dieta.nome, dieta_id=dieta.id,
            dia_mes=1, hr_almoco=True, ativo=True,
        )
        card.set_itens({
            'acompanhamento': 'ARROZ',
            'prato_base': 'FEIJAO',
            'gramaturas': {
                'acompanhamento': {'qtd': 200, 'un': 'g'},
                'prato_base': {'qtd': 50, 'un': 'g'},
            },
        })
        db.session.add(card)
        db.session.commit()
        invalidar_cache_cardapios()

        macros = macros_da_dieta('BRANDA GRAMATURA', 100, date(2026, 12, 6))
        self.assertEqual(macros['vet'], 225)
        self.assertEqual(macros['hc'], 45)
        self.assertEqual(macros['lip'], 2.5)
        self.assertEqual(macros['ptn'], 8)
        self.assertIn('almoço', macros['fonte'])
        self.assertIn('cardápio de BRANDA GRAMATURA', macros['fonte'])

        metade = macros_da_dieta('BRANDA GRAMATURA', 50, date(2026, 12, 6))
        self.assertEqual(metade['vet'], 112.5)
        self.assertEqual(metade['ptn'], 4)

        direto = macros_da_dieta('SOPA TESTE', 100, date(2026, 12, 6))
        self.assertEqual(direto['vet'], 80)
        self.assertEqual(direto['fonte'], 'SOPA TESTE')
        self.assertTrue(direto['calculado'])
        self.assertIsNone(macros_da_dieta('DIETA SEM CARDAPIO', 100, date(2026, 12, 6)))

        card_nome = NutCardapio(
            tipo='pequenas', dieta='DIETA QTD NO NOME', dieta_id=None,
            dia_mes=6, hr_desjejum=True, ativo=True,
        )
        dieta_qtd = NutDieta(nome='DIETA QTD NO NOME', categoria='basica', ativo=True)
        db.session.add(dieta_qtd)
        db.session.flush()
        card_nome.dieta_id = dieta_qtd.id
        db.session.add(NutAlimento(
            tabela_id=tabela.id, nome='SUCO TESTE', ativo=True,
            cal_total=40, qtd_carboidratos=10, qtd_gordura=0, qtd_proteina=0,
        ))
        card_nome.set_itens({'bebida': 'SUCO TESTE 200 ML'})
        sem_tab = NutDieta(nome='DIETA PORCAO SOLTA', categoria='basica', ativo=True)
        db.session.add(sem_tab)
        db.session.flush()
        card_solta = NutCardapio(
            tipo='pequenas', dieta=sem_tab.nome, dieta_id=sem_tab.id,
            dia_mes=6, hr_colacao=True, ativo=True,
        )
        card_solta.set_itens({
            'prato1': 'COMIDA SEM TABELA',
            'gramaturas': {'prato1': {'qtd': 80, 'un': 'g'}},
        })
        db.session.add(card_nome)
        db.session.add(card_solta)
        db.session.commit()
        invalidar_cache_cardapios()

        pelo_nome = macros_da_dieta('DIETA QTD NO NOME', 100, date(2026, 12, 6))
        self.assertEqual(pelo_nome['vet'], 80)
        self.assertEqual(pelo_nome['porcoes'][0]['qtd'], 200)
        self.assertEqual(pelo_nome['porcoes'][0]['un'], 'ml')
        solta = macros_da_dieta('DIETA PORCAO SOLTA', 100, date(2026, 12, 6))
        self.assertFalse(solta['calculado'])
        self.assertIsNone(solta['vet'])
        self.assertEqual(solta['porcoes'][0]['nome'], 'COMIDA SEM TABELA')
        self.assertEqual(solta['porcoes'][0]['qtd'], 80)
        self.assertFalse(solta['porcoes'][0]['cadastrado'])

    def test_rotulo_segue_vd_de_2000_kcal(self):
        from nutricao_clinico import montar_tabela_rotulo

        tabela = montar_tabela_rotulo({
            'kcal': 76, 'carb': 10, 'ptn': 2.6, 'gord': 2.6,
            'sat': 1.1, 'trans': 0.3, 'fibra': 0, 'sodio': 258,
        }, 'Porção 40 g')
        por_nome = {linha['nome']: linha for linha in tabela['linhas']}
        self.assertEqual(por_nome['Valor energético']['qtd'], '76 kcal = 318 kJ')
        self.assertEqual(por_nome['Valor energético']['vd'], '4%')
        self.assertEqual(por_nome['Carboidratos']['qtd'], '10 g')
        self.assertEqual(por_nome['Carboidratos']['vd'], '3%')
        self.assertEqual(por_nome['Proteínas']['qtd'], '2,6 g')
        self.assertEqual(por_nome['Proteínas']['vd'], '3%')
        self.assertEqual(por_nome['Gorduras totais']['vd'], '5%')
        self.assertEqual(por_nome['Gorduras saturadas']['qtd'], '1,1 g')
        self.assertEqual(por_nome['Gorduras saturadas']['vd'], '5%')
        self.assertEqual(por_nome['Gorduras trans']['qtd'], '0,3 g')
        self.assertEqual(por_nome['Gorduras trans']['vd'], '**')
        self.assertEqual(por_nome['Fibra alimentar']['vd'], '0%')
        self.assertEqual(por_nome['Sódio']['qtd'], '258 mg')
        self.assertEqual(por_nome['Sódio']['vd'], '11%')

    def test_tabela_da_refeicao_usa_so_o_horario(self):
        from models_nutricao import NutAlimento, NutCardapio, NutDieta, NutTabelaNutrientes
        from nutricao_clinico import tabela_nutricional_refeicao
        from nutricao_service import invalidar_cache_cardapios

        tabela = NutTabelaNutrientes(nome='Tabela refeicao', ativo=True)
        db.session.add(tabela)
        db.session.flush()
        db.session.add(NutAlimento(
            tabela_id=tabela.id, nome='PAO ROTULO', ativo=True,
            cal_total=250, qtd_carboidratos=40, qtd_gordura=2, qtd_proteina=8,
        ))
        dieta = NutDieta(nome='DIETA SO DESJEJUM', categoria='basica', ativo=True)
        db.session.add(dieta)
        db.session.flush()
        card = NutCardapio(
            tipo='pequenas', dieta=dieta.nome, dieta_id=dieta.id,
            dia_mes=6, hr_desjejum=True, ativo=True,
        )
        card.set_itens({
            'bebida': 'PAO ROTULO',
            'gramaturas': {'bebida': {'qtd': 40, 'un': 'g'}},
        })
        db.session.add(card)
        db.session.commit()
        invalidar_cache_cardapios()

        desjejum = tabela_nutricional_refeicao('DIETA SO DESJEJUM', 'desjejum', date(2026, 12, 6))
        self.assertFalse(desjejum['vazio'])
        self.assertEqual(desjejum['porcao'], 'Porção 40 g')
        self.assertEqual(desjejum['linhas'][0]['qtd'], '100 kcal = 418 kJ')
        almoco = tabela_nutricional_refeicao('DIETA SO DESJEJUM', 'almoco', date(2026, 12, 6))
        self.assertTrue(almoco['vazio'])


if __name__ == '__main__':
    unittest.main()
