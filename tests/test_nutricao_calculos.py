#!/usr/bin/env python3
"""Fórmulas da análise nutricional (módulo puro, sem banco)."""
import math
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)

import nutricao_calculos as c  # noqa: E402


class FormulasTest(unittest.TestCase):
    def test_imc_70kg_170cm(self):
        self.assertAlmostEqual(c.imc(70, 170), 24.22, places=2)
        self.assertEqual(round(c.imc(70, 170), 1), 24.2)

    def test_classificacao_imc_adulto(self):
        self.assertEqual(c.classificar_imc(18.4, 40)['faixa'], 'baixo_peso')
        self.assertEqual(c.classificar_imc(18.5, 40)['faixa'], 'eutrofia')
        self.assertEqual(c.classificar_imc(24.9, 40)['faixa'], 'eutrofia')
        self.assertEqual(c.classificar_imc(25, 40)['faixa'], 'sobrepeso')
        self.assertEqual(c.classificar_imc(29.9, 40)['faixa'], 'sobrepeso')
        self.assertEqual(c.classificar_imc(30, 40)['faixa'], 'obesidade')

    def test_classificacao_imc_idoso_configuravel(self):
        self.assertEqual(c.classificar_imc(21.5, 70)['faixa'], 'baixo_peso')
        self.assertEqual(c.classificar_imc(24, 70)['faixa'], 'eutrofia')
        self.assertEqual(c.classificar_imc(27, 70)['faixa'], 'eutrofia')
        self.assertEqual(c.classificar_imc(28, 70)['faixa'], 'sobrepeso')
        cfg = c.normalizar_parametros({'imc': {'idoso_baixo_peso': 23}})
        self.assertEqual(c.classificar_imc(22.5, 70, cfg)['faixa'], 'baixo_peso')
        # Sem idade conta como adulto.
        self.assertEqual(c.classificar_imc(21.5, None)['faixa'], 'eutrofia')

    def test_peso_teorico(self):
        self.assertAlmostEqual(c.peso_teorico(170), 63.58, places=2)
        self.assertAlmostEqual(c.peso_teorico(170, 24), 69.36, places=2)

    def test_perda_peso_80_para_72(self):
        self.assertAlmostEqual(c.perda_peso_pct(80, 72), 10.0)

    def test_alerta_perda_por_periodo(self):
        self.assertEqual(c.alerta_perda_peso(5, 1)['nivel'], 'alerta')        # ≥ 5% em 1 mês
        self.assertIsNone(c.alerta_perda_peso(4.9, 1))
        self.assertEqual(c.alerta_perda_peso(7.5, 3)['nivel'], 'alerta')      # ≥ 7,5% em 3 meses
        self.assertIsNone(c.alerta_perda_peso(7, 2))                          # 2 meses usa a janela de 3
        self.assertEqual(c.alerta_perda_peso(10, 6)['nivel'], 'alerta')       # ≥ 10% em 6 meses
        self.assertIsNone(c.alerta_perda_peso(9.9, 6))
        self.assertIn('clinicamente significativa', c.alerta_perda_peso(5, 1)['texto'])
        self.assertEqual(c.alerta_perda_peso(21, 12)['nivel'], 'alerta')      # > 20% em 1 ano
        self.assertEqual(c.alerta_perda_peso(10, None)['nivel'], 'info')      # sem período
        self.assertIsNone(c.alerta_perda_peso(-3, 1))                         # ganhou peso

    def test_fator_termico(self):
        self.assertAlmostEqual(c.fator_termico(38), 1.13)
        self.assertEqual(c.fator_termico(37), 1.0)
        self.assertEqual(c.fator_termico(36.5), 1.0)
        cfg = c.normalizar_parametros({'fator_termico': {'por_grau': 0.10}})
        self.assertAlmostEqual(c.fator_termico(39, cfg), 1.2)
        self.assertIsNone(c.fator_termico(''))

    def test_get_e_get_por_kg(self):
        total = c.get_total(1400, 1.2, 1.2, 1.13)
        self.assertAlmostEqual(total, 2278.08, places=2)
        self.assertEqual(round(total), 2278)
        self.assertEqual(round(c.get_por_kg(total, 70), 1), 32.5)

    def test_cmb(self):
        self.assertEqual(round(c.cmb(28, 15), 1), 23.3)
        self.assertEqual(round(c.cmb(28, 15, 0.314), 1), 23.3)

    def test_panturrilha(self):
        self.assertEqual(c.alerta_panturrilha(30.5)['nivel'], 'alerta')
        self.assertIsNone(c.alerta_panturrilha(31))
        self.assertIsNone(c.alerta_panturrilha(None))

    def test_abdomen(self):
        self.assertEqual(c.classificar_abdomen(93, 'M')['faixa'], 'normal')
        self.assertEqual(c.classificar_abdomen(94, 'M')['faixa'], 'aumentado')
        self.assertEqual(c.classificar_abdomen(102, 'M')['faixa'], 'alto')
        self.assertEqual(c.classificar_abdomen(80, 'F')['faixa'], 'aumentado')
        self.assertEqual(c.classificar_abdomen(88, 'F')['faixa'], 'alto')
        self.assertIsNone(c.classificar_abdomen(100, ''))

    def test_macros(self):
        m = c.distribuicao_macros(hc_g=250, ptn_g=75, lip_g=60, vet_kcal=1900)
        self.assertEqual(m['itens']['hc']['kcal'], 1000)
        self.assertEqual(m['itens']['ptn']['kcal'], 300)
        self.assertEqual(m['itens']['lip']['kcal'], 540)
        self.assertEqual(m['soma_kcal'], 1840)
        self.assertEqual(m['diferenca_kcal'], -60)
        self.assertAlmostEqual(m['itens']['hc']['pct_vet'], 52.63, places=2)
        sem_vet = c.distribuicao_macros(250, None, None, None)
        self.assertIsNone(sem_vet['itens']['hc']['pct_vet'])
        self.assertIsNone(sem_vet['itens']['ptn']['kcal'])

    def test_proteina(self):
        self.assertEqual(c.proteina_dia(1.5, 70), 105)
        self.assertIsNone(c.alerta_proteina(1.5))
        self.assertEqual(c.alerta_proteina(0.5)['nivel'], 'atencao')
        self.assertEqual(c.alerta_proteina(2.5)['nivel'], 'atencao')

    def test_vet_get(self):
        dif = c.diferenca_vet_get(1800, 2000)
        self.assertEqual(dif['kcal'], -200)
        self.assertEqual(dif['pct'], -10)
        self.assertIsNone(c.diferenca_vet_get(1800, None))

    def test_confiabilidade_do_peso(self):
        self.assertIsNone(c.alerta_confiabilidade_peso())
        alerta = c.alerta_confiabilidade_peso(edema=True, acamado=True)
        self.assertIn('edema', alerta['texto'])
        self.assertIn('acamado', alerta['texto'])


class SemValoresInvalidosTest(unittest.TestCase):
    def test_campos_vazios_nao_geram_nan(self):
        r = c.avaliar({'peso_atual': '', 'estatura_cm': 'abc', 'peso_habitual': None})
        for chave in ('imc', 'peso_teorico', 'perda_peso', 'geb', 'get', 'get_kg', 'cmb', 'ptn_g_dia'):
            self.assertIsNone(r[chave], chave)
        self.assertEqual(r['alertas'], [])

    def test_nan_e_zero(self):
        self.assertIsNone(c.num('nan'))
        self.assertIsNone(c.num(float('inf')))
        self.assertIsNone(c.imc(70, 0))
        self.assertIsNone(c.get_por_kg(2000, 0))
        self.assertIsNone(c.perda_peso_pct(0, 70))

    def test_fmt_mostra_traco(self):
        self.assertEqual(c.fmt(None), '—')
        self.assertEqual(c.fmt(''), '—')
        self.assertEqual(c.fmt(24.2156, 1), '24,2')
        self.assertEqual(c.fmt(2278.08, 0, ' kcal'), '2.278 kcal')

    def test_virgula_decimal(self):
        self.assertAlmostEqual(c.imc('70,0', '170'), 24.22, places=2)


class ParametrosTest(unittest.TestCase):
    def test_padrao_nao_e_alterado(self):
        cfg = c.normalizar_parametros({'imc': {'adulto_baixo_peso': 19}})
        self.assertEqual(cfg['imc']['adulto_baixo_peso'], 19)
        self.assertEqual(c.PARAMETROS_PADRAO['imc']['adulto_baixo_peso'], 18.5)

    def test_ignora_lixo(self):
        cfg = c.normalizar_parametros({
            'imc': {'adulto_baixo_peso': 'x', 'inexistente': 3},
            'perda_peso': [{'meses': 'a', 'limite_pct': 5}],
            'proteina_g_kg': {'min': 3, 'max': 1},
        })
        self.assertEqual(cfg['imc']['adulto_baixo_peso'], 18.5)
        self.assertNotIn('inexistente', cfg['imc'])
        self.assertEqual(len(cfg['perda_peso']), 4)
        self.assertEqual(cfg['proteina_g_kg'], {'min': 1, 'max': 3})

    def test_avaliar_completo(self):
        r = c.avaliar({
            'peso_atual': 70, 'estatura_cm': 170, 'peso_habitual': 80, 'periodo_perda_meses': 1,
            'sexo': 'M', 'idade': 40, 'temperatura': 38, 'circ_panturrilha': 29,
            'circ_abdomen': 103, 'ptn_g_kg': 1.5, 'edema': 'on',
        }, macros={'vet': 1800, 'hc': 250, 'ptn': 70, 'lip': 50})
        self.assertAlmostEqual(r['fator_termico_sugerido'], 1.13)
        self.assertAlmostEqual(r['fator_termico_usado'], 1.13)
        # Edema: o peso das fórmulas passa a ser o habitual (80 kg).
        self.assertEqual(r['peso_calculado'], 80)
        self.assertEqual(r['ptn_g_dia'], 120)
        self.assertEqual(r['abdomen_classificacao']['faixa'], 'alto')
        textos = ' '.join(a['texto'] for a in r['alertas'])
        for trecho in ('edema', 'Perda de 12,5%', 'Panturrilha', 'Abdômen'):
            self.assertIn(trecho, textos)
        self.assertLess(r['vet_get']['kcal'], 0)
        self.assertFalse(any(isinstance(v, float) and math.isnan(v) for v in r.values()))



def campos(entrada, cfg=None):
    return c.calcular_necessidades(entrada, cfg)['campos']


def valor(entrada, nome, cfg=None):
    return campos(entrada, cfg)[nome]['valor']


MULHER_89 = {'sexo': 'F', 'idade': 89, 'peso_atual': 60, 'estatura_cm': 164,
             'fator_atividade': 1.2, 'fator_injuria': 1, 'fator_termico': 1, 'manuais': []}


class CalcularNecessidadesTest(unittest.TestCase):
    def test_exemplo_do_documento_mulher_89_anos(self):
        r = campos(MULHER_89)
        self.assertEqual(r['imc']['valor'], 22.31)
        self.assertEqual(r['peso_teorico']['valor'], 59.2)
        self.assertEqual(r['peso_calculado']['valor'], 60)
        self.assertEqual(r['geb']['valor'], 1019)
        self.assertEqual(r['get']['valor'], 1223)
        self.assertEqual(r['get_kg']['valor'], 20.4)
        self.assertTrue(all(cp['origem'] == 'auto' for cp in r.values()))
        self.assertTrue(all(isinstance(cp['avisos'], list) for cp in r.values()))

    def test_homem_mifflin(self):
        r = campos({'sexo': 'M', 'idade': 40, 'peso_atual': 70, 'estatura_cm': 170, 'manuais': []})
        # 10×70 + 6,25×170 − 5×40 + 5 = 1567,5 → 1568
        self.assertEqual(r['geb']['valor'], 1568)
        self.assertEqual(r['get']['valor'], 1882)       # 1568 × 1,2 = 1881,6
        self.assertEqual(r['get_kg']['valor'], 26.9)
        self.assertEqual(r['imc']['valor'], 24.22)

    def test_sexo_nao_informado_nao_calcula_geb(self):
        r = campos(dict(MULHER_89, sexo=''))
        self.assertIsNone(r['geb']['valor'])
        self.assertIsNone(r['get']['valor'])
        self.assertIsNone(r['get_kg']['valor'])
        self.assertIn('Informe o sexo para calcular o GEB', r['geb']['avisos'])
        self.assertEqual(r['imc']['valor'], 22.31)      # o resto continua calculando
        self.assertIsNone(valor(dict(MULHER_89, sexo='O'), 'geb'))

    def test_harris_benedict_configuravel(self):
        cfg = c.normalizar_parametros({'geb_formula': 'harris-benedict'})
        r = campos({'sexo': 'M', 'idade': 40, 'peso_atual': 70, 'estatura_cm': 170, 'manuais': []}, cfg)
        self.assertEqual(r['geb']['valor'], 1609)       # 1609,4
        self.assertEqual(r['get']['valor'], 1931)       # 1609 × 1,2 = 1930,8
        self.assertEqual(c.normalizar_parametros({'geb_formula': 'outra'})['geb_formula'], 'mifflin')

    def test_imc_30_usa_peso_ajustado(self):
        r = campos({'sexo': 'M', 'idade': 50, 'peso_atual': 100, 'estatura_cm': 170, 'manuais': []})
        self.assertEqual(r['imc']['valor'], 34.6)
        teorico = r['peso_teorico']['valor']            # 22 × 1,7² = 63,6
        self.assertEqual(teorico, 63.6)
        self.assertEqual(r['peso_calculado']['valor'], 72.7)   # 63,6 + 0,25 × 36,4
        self.assertIn('ajustado', r['peso_calculado']['regra'])
        # GEB com o peso ajustado: 727 + 1062,5 − 250 + 5 = 1544,5 → 1545
        self.assertEqual(r['geb']['valor'], 1545)

    def test_edema_ou_ascite(self):
        com_habitual = campos(dict(MULHER_89, edema=True, peso_habitual=55))
        self.assertEqual(com_habitual['peso_calculado']['valor'], 55)
        self.assertIn('Peso pode não ser confiável', com_habitual['peso_calculado']['avisos'])
        self.assertIn('habitual', com_habitual['peso_calculado']['regra'])
        sem_habitual = campos(dict(MULHER_89, ascite='on'))
        self.assertEqual(sem_habitual['peso_calculado']['valor'], 59.2)
        self.assertIn('teórico', sem_habitual['peso_calculado']['regra'])
        # Edema vence o IMC ≥ 30.
        obeso = campos({'peso_atual': 100, 'estatura_cm': 170, 'edema': True, 'manuais': []})
        self.assertEqual(obeso['peso_calculado']['valor'], 63.6)

    def test_febre_fator_termico(self):
        r = campos(dict(MULHER_89, temperatura=38.5))
        self.assertEqual(r['fator_termico']['valor'], 1.2)   # 1 + 0,13 × 1,5 = 1,195 → 1,20
        self.assertEqual(r['get']['valor'], 1467)            # 1019 × 1,2 × 1,195
        self.assertEqual(valor(dict(MULHER_89, temperatura=36.8), 'fator_termico'), 1)

    def test_edicao_manual_nao_e_sobrescrita(self):
        r = campos(dict(MULHER_89, temperatura=39, fator_termico='1,1', manuais=['fator_termico']))
        self.assertEqual(r['fator_termico']['valor'], 1.1)
        self.assertEqual(r['fator_termico']['origem'], 'manual')
        self.assertEqual(r['fator_termico']['auto'], 1.26)
        r = campos(dict(MULHER_89, peso_calculado=58, manuais=['peso_calculado']))
        self.assertEqual(r['peso_calculado']['valor'], 58)
        self.assertEqual(r['geb']['valor'], 999)             # 1019 − 10 × 2
        # Fora da lista de manuais o digitado é trocado pelo automático.
        self.assertEqual(valor(dict(MULHER_89, peso_calculado=58), 'peso_calculado'), 60)

    def test_acamado_sugere_atividade(self):
        r = campos(dict(MULHER_89, acamado=True, fator_atividade=1.3, manuais=['fator_atividade']))
        self.assertEqual(r['fator_atividade']['valor'], 1.3)
        self.assertTrue(any('acamado' in a for a in r['fator_atividade']['avisos']))
        self.assertEqual(valor(dict(MULHER_89, acamado=True), 'fator_atividade'), 1.2)

    def test_campos_vazios_viram_none(self):
        r = campos({'peso_atual': '', 'estatura_cm': None, 'idade': '', 'sexo': '', 'manuais': []})
        for nome in ('imc', 'peso_teorico', 'peso_calculado', 'perda_peso', 'geb', 'get', 'get_kg',
                     'ptn_g_dia', 'gordura', 'cmb', 'macro_vet', 'adequacao_vet', 'adequacao_ptn'):
            self.assertIsNone(r[nome]['valor'], nome)
        for cp in r.values():
            self.assertFalse(isinstance(cp['valor'], float) and math.isnan(cp['valor']))

    def test_validacao_de_faixas(self):
        r = c.calcular_necessidades({'peso_atual': '-3', 'estatura_cm': '1700', 'idade': 'abc', 'manuais': []})
        self.assertIn('peso_atual', r['validacao'])
        self.assertIn('estatura_cm', r['validacao'])
        self.assertIn('idade', r['validacao'])
        self.assertIsNone(r['campos']['imc']['valor'])
        self.assertEqual(c.calcular_necessidades({'peso_atual': '0', 'manuais': []})['validacao']['peso_atual'],
                         'Informe um valor maior que zero.')

    def test_perda_de_peso(self):
        self.assertIsNone(valor(MULHER_89, 'perda_peso'))     # sem peso habitual: "—"
        r = campos(dict(MULHER_89, peso_habitual=66, periodo_perda_meses=1))
        self.assertEqual(r['perda_peso']['valor'], 9.1)
        self.assertIn('Clinicamente significativa', r['perda_peso']['avisos'])
        r = campos(dict(MULHER_89, peso_habitual=62, periodo_perda_meses=6))
        self.assertEqual(r['perda_peso']['valor'], 3.2)
        self.assertEqual(r['perda_peso']['avisos'], [])

    def test_proteina_sugerida(self):
        r = campos(MULHER_89)
        self.assertEqual(r['ptn_g_kg']['valor'], 1.0)
        self.assertEqual(r['ptn_g_dia']['valor'], 60.0)
        cfg = c.normalizar_parametros({'proteina_sugerida': {'idoso': 1.3}})
        self.assertEqual(valor(MULHER_89, 'ptn_g_dia', cfg), 78.0)

    def test_gordura_durnin_e_cmb(self):
        base = dict(MULHER_89, prega_biceps=10, prega_triceps=12, prega_subescapular=14,
                    prega_suprailiaca=16, circ_braco=30)
        r = campos(dict(base, sexo='M', idade=40))
        self.assertEqual(r['gordura']['valor'], 25.1)
        self.assertEqual(r['cmb']['valor'], 26.2)            # 30 − 0,314 × 12
        mulher = campos(dict(base, idade=25))
        self.assertEqual(mulher['gordura']['valor'], 27.4)   # D = 1,1599 − 0,0717 × log10(52)
        sem_sexo = campos(dict(base, sexo=''))
        self.assertIsNone(sem_sexo['gordura']['valor'])
        self.assertTrue(sem_sexo['gordura']['avisos'])
        self.assertIsNone(valor(dict(MULHER_89, prega_biceps=10), 'gordura'))
        self.assertIsNone(valor(MULHER_89, 'cmb'))

    def test_adequacao_da_dieta(self):
        macros = {'vet': 1200, 'hc': 150, 'lip': 40, 'ptn': 50}
        r = campos(dict(MULHER_89, macros=macros))
        self.assertEqual(r['macro_vet']['valor'], 1200)
        self.assertEqual(r['adequacao_vet']['valor'], 98.1)  # 1200 ÷ 1223
        self.assertEqual(r['adequacao_vet']['nivel'], 'ok')
        self.assertEqual(r['adequacao_ptn']['valor'], 83.3)  # 50 ÷ 60
        self.assertEqual(r['adequacao_ptn']['nivel'], 'atencao')
        sem_dieta = campos(MULHER_89)
        self.assertIsNone(sem_dieta['adequacao_vet']['valor'])

    def test_vet_digitado_substitui_o_da_dieta(self):
        macros = {'vet': 1200, 'hc': 150, 'lip': 40, 'ptn': 50}
        r = campos(dict(MULHER_89, macros=macros, macro_vet='900', manuais=['macro_vet']))
        self.assertEqual(r['macro_vet']['valor'], 900)
        self.assertEqual(r['macro_vet']['origem'], 'manual')
        self.assertEqual(r['macro_hc']['valor'], 150)
        self.assertEqual(r['macro_hc']['origem'], 'auto')
        av = c.avaliar(dict(MULHER_89, macro_vet=900, manuais=['macro_vet']), macros=macros)
        self.assertEqual(av['vet_get']['kcal'], -323)
        self.assertEqual(av['macros']['vet'], 900)


if __name__ == '__main__':
    unittest.main()
