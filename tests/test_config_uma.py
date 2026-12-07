#!/usr/bin/env python3
"""Configuração da U.M.A.: via padrão, gotejamento, estoque e validade."""
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import NutMapaRefeicao  # noqa: E402
from nutricao_service import (  # noqa: E402
    calcular_gotejamento_uma,
    config_uma_dict,
    layout_etiqueta_impressao,
    relatorio_faturamento,
    salvar_config_uma,
    seed_nutricao,
)
from datetime import date  # noqa: E402


class ConfigUmaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()
        seed_nutricao()
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def test_continuo_divide_por_15(self):
        self.assertEqual(calcular_gotejamento_uma(300, {'gotejamento_metodo': 'continuo'}), 20)
        self.assertEqual(
            calcular_gotejamento_uma('280', {'gotejamento_metodo': 'calculado', 'gotejamento_horas': 3.5}),
            80,
        )

    def test_grava_via_agua_e_validade(self):
        cfg = salvar_config_uma({
            'via_enteral': 'sne',
            'via_suplemento': 'chuca',
            'via_formula': 'lve',
            'via_agua': 'vo',
            'volume_agua': '50,0',
            'gotejamento_metodo': 'calculado',
            'gotejamento_horas': '3,5',
            'validades': [
                {'horario': '6:00', 'valido_ate': '10:00'},
                {'horario': '99:00', 'valido_ate': '10:00'},
            ],
        })
        self.assertEqual(cfg['via_enteral'], 'SNE')
        self.assertEqual(cfg['via_formula'], 'LVE')
        self.assertEqual(cfg['volume_agua'], 50)
        self.assertEqual(cfg['gotejamento_metodo'], 'calculado')
        self.assertEqual(cfg['gotejamento_horas'], 3.5)
        self.assertEqual(cfg['horas_divisao'], 3.5)
        self.assertEqual(cfg['validades'], [{'horario': '06:00', 'valido_ate': '10:00'}])
        de_novo = config_uma_dict()
        self.assertEqual(de_novo['via_enteral'], 'SNE')

    def test_calculado_sem_hora_recusa(self):
        with self.assertRaises(ValueError):
            salvar_config_uma({
                'gotejamento_metodo': 'calculado',
                'gotejamento_horas': '0',
            })

    def test_pagina_e_api(self):
        pagina = self.client.get('/nutricao/configuracoes')
        self.assertEqual(pagina.status_code, 200)
        html = pagina.get_data(as_text=True)
        self.assertIn('Definir via padrão', html)
        self.assertIn('Água para lavagem dos frascos', html)
        self.assertIn('Método de gotejamento', html)
        self.assertIn('Validade das etiquetas', html)
        self.assertIn('Configuração da etiqueta', html)
        self.assertIn('Análise nutricional na etiqueta', html)
        self.assertIn('Tamanho da etiqueta', html)
        self.assertIn('id="etiAnalise"', html)
        self.assertIn('id="etiMenor"', html)
        self.assertIn('id="etiMaior"', html)
        self.assertIn('Tachado duplo', html)
        self.assertIn('Pimaco 6080', html)
        self.assertIn('Contínuo (vol/15)', html)
        api = self.client.get('/nutricao/api/config-uma')
        self.assertEqual(api.status_code, 200)
        corpo = api.get_json()
        self.assertIn(corpo['gotejamento_metodo'], ('continuo', 'calculado'))

    def test_agua_de_lavagem_entra_no_faturamento(self):
        salvar_config_uma({
            'agua_coluna': 'ÁGUA MINERAL (COPO - 200ML)',
            'gotejamento_metodo': 'continuo',
            'gotejamento_horas': '3,5',
        })
        hoje = date.today()
        linha = NutMapaRefeicao(
            data_refeicao=hoje,
            clinica='CTI',
            enfermaria='A',
            leito='1',
            nome='PACIENTE AGUA',
            ativo=True,
            enteral=json.dumps({'uma_itens': [{
                'dieta': 'DIETA TESTE',
                'vol_dieta': '280',
                'vol_agua': '40',
            }]}),
        )
        db.session.add(linha)
        db.session.commit()
        rel = relatorio_faturamento(hoje, hoje, tipo='total_formulas')
        itens = {item['item']: item['qtd'] for item in rel['formulas']}
        self.assertGreaterEqual(itens.get('ÁGUA MINERAL (COPO - 200ML)', 0), 1)
        db.session.delete(linha)
        db.session.commit()

    def test_layout_etiqueta_grava_fonte(self):
        cfg = salvar_config_uma({
            'layout_etiquetas': {
                'pimaco_6080': {
                    'campos': [{
                        'campo': 'nome',
                        'prefixo': 'Paciente ',
                        'x': 4,
                        'y': 10,
                        'w': 80,
                        'fonte': 'Aptos',
                        'estilo': 'negrito_italico',
                        'tamanho': 12,
                        'cor': '#112233',
                        'sublinhado': 'duplo',
                        'cor_sublinhado': '#ff0000',
                        'maiusculas': True,
                        'tachado': True,
                    }, {
                        'campo': 'NAO_EXISTE',
                        'prefixo': 'sumir',
                    }],
                },
                'ruim id': {'campos': []},
            },
        })
        bloco = cfg['layout_etiquetas']['pimaco_6080']['campos']
        self.assertEqual(len(bloco), 1)
        self.assertEqual(bloco[0]['fonte'], 'Aptos')
        self.assertEqual(bloco[0]['estilo'], 'negrito_italico')
        self.assertTrue(bloco[0]['maiusculas'])
        self.assertNotIn('ruim id', cfg['layout_etiquetas'])
        impresso = layout_etiqueta_impressao('pimaco_6080')
        self.assertEqual(len(impresso), 1)
        css = impresso[0]['estilo_css']
        self.assertIn('font-weight:700', css)
        self.assertIn('font-style:italic', css)
        self.assertIn('text-transform:uppercase', css)
        self.assertIn('text-decoration-line:underline line-through', css)
        self.assertIn('Aptos', css)
        sugerido = layout_etiqueta_impressao('pimaco_6180')
        self.assertEqual(sugerido[0]['campo'], 'clinica')
        self.assertIn('text-transform:uppercase', sugerido[0]['estilo_css'])
        self.assertIn('position:absolute', sugerido[0]['estilo_css'])
        de_novo = config_uma_dict()
        self.assertEqual(de_novo['layout_etiquetas']['pimaco_6080']['campos'][0]['fonte'], 'Aptos')

    def test_opcoes_etiqueta_liga_analise_e_limita_tamanho(self):
        cfg = salvar_config_uma({
            'etiqueta_opcoes': {'analise_nutricional': 'sim', 'escala': 999},
        })
        self.assertTrue(cfg['etiqueta_opcoes']['analise_nutricional'])
        self.assertEqual(cfg['etiqueta_opcoes']['escala'], 130)
        cfg = salvar_config_uma({
            'etiqueta_opcoes': {'analise_nutricional': False, 'escala': 8},
        })
        self.assertFalse(cfg['etiqueta_opcoes']['analise_nutricional'])
        self.assertEqual(cfg['etiqueta_opcoes']['escala'], 60)
        self.assertEqual(config_uma_dict()['etiqueta_opcoes']['escala'], 60)

    def test_impressao_mostra_rotulo_quando_ativado(self):
        from models_nutricao import (
            NutAlimento, NutAlimentoNutriente, NutCardapio, NutDieta,
            NutMapaRefeicao, NutTabelaNutrientes,
        )
        from nutricao_service import gerar_impressao_etiquetas, invalidar_cache_cardapios

        salvar_config_uma({
            'etiqueta_opcoes': {'analise_nutricional': True, 'escala': 80},
        })
        tabela = NutTabelaNutrientes(nome='Tabela etiqueta', ativo=True)
        db.session.add(tabela)
        db.session.flush()
        arroz = NutAlimento(
            tabela_id=tabela.id, nome='ARROZ ROTULO', ativo=True,
            cal_total=100, qtd_carboidratos=20, qtd_gordura=1, qtd_proteina=3,
        )
        db.session.add(arroz)
        db.session.flush()
        db.session.add(NutAlimentoNutriente(
            alimento_id=arroz.id, nutriente='Sódio', quantidade=100, unidade='mg',
        ))
        db.session.add(NutAlimento(
            tabela_id=tabela.id, nome='FEIJAO ROTULO', ativo=True,
            cal_total=50, qtd_carboidratos=10, qtd_gordura=1, qtd_proteina=4,
        ))
        dieta = NutDieta(nome='BRANDA ROTULO', categoria='basica', ativo=True)
        db.session.add(dieta)
        db.session.flush()
        card = NutCardapio(
            tipo='grandes', dieta=dieta.nome, dieta_id=dieta.id,
            dia_mes=6, hr_almoco=True, ativo=True,
        )
        card.set_itens({
            'acompanhamento': 'ARROZ ROTULO',
            'prato_base': 'FEIJAO ROTULO',
            'gramaturas': {
                'acompanhamento': {'qtd': 200, 'un': 'g'},
                'prato_base': {'qtd': 50, 'un': 'g'},
            },
        })
        db.session.add(card)
        linha = NutMapaRefeicao(
            data_refeicao=date(2026, 12, 6),
            clinica='CTI',
            leito='3',
            nome='PACIENTE ROTULO',
            dieta='BRANDA ROTULO',
            ativo=True,
            fl_almoco=True,
        )
        db.session.add(linha)
        db.session.commit()
        invalidar_cache_cardapios()

        rel = gerar_impressao_etiquetas(
            data_ref=date(2026, 12, 6), horario='almoco', modelo_id='pimaco_6080',
        )
        eti = next(item for item in rel['etiquetas'] if item['nome'] == 'PACIENTE ROTULO')
        self.assertEqual(rel['escala'], 80)
        self.assertEqual(rel['escala_css'], '0.80')
        self.assertTrue(rel['analise_nutricional'])
        self.assertEqual(eti['nutri']['porcao'], 'Porção 250 g')
        self.assertEqual(eti['nutri']['linhas'][0]['qtd'], '225 kcal = 941 kJ')
        sodio = next(l for l in eti['nutri']['linhas'] if l['nome'] == 'Sódio')
        self.assertEqual(sodio['qtd'], '200 mg')
        html = self.client.get(
            '/nutricao/impressao-etiquetas/imprimir?data=2026-12-06&horario=almoco&modelo=pimaco_6080'
        ).get_data(as_text=True)
        self.assertIn('INFORMAÇÃO NUTRICIONAL', html)
        self.assertIn('--f: 0.80', html)
        self.assertIn('Porção 250 g', html)

        salvar_config_uma({
            'etiqueta_opcoes': {'analise_nutricional': False, 'escala': 100},
        })
        html_off = self.client.get(
            '/nutricao/impressao-etiquetas/imprimir?data=2026-12-06&horario=almoco&modelo=pimaco_6080'
        ).get_data(as_text=True)
        self.assertNotIn('INFORMAÇÃO NUTRICIONAL', html_off)
        self.assertNotIn('<div class="label-corpo"', html_off)


if __name__ == '__main__':
    unittest.main()
