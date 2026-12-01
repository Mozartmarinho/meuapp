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
        self.assertEqual(c.classificar_imc(28, 70)['faixa'], 'excesso')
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
        self.assertEqual(c.alerta_perda_peso(6, 1)['nivel'], 'alerta')        # > 5% em 1 mês
        self.assertIsNone(c.alerta_perda_peso(5, 1))
        self.assertEqual(c.alerta_perda_peso(8, 3)['nivel'], 'alerta')        # > 7,5% em 3 meses
        self.assertIsNone(c.alerta_perda_peso(7, 2))                          # 2 meses usa a janela de 3
        self.assertEqual(c.alerta_perda_peso(10.5, 6)['nivel'], 'alerta')     # > 10% em 6 meses
        self.assertIsNone(c.alerta_perda_peso(10, 6))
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
        self.assertEqual(r['ptn_g_dia'], 105)
        self.assertEqual(r['abdomen_classificacao']['faixa'], 'alto')
        textos = ' '.join(a['texto'] for a in r['alertas'])
        for trecho in ('edema', 'Perda de 12,5%', 'Panturrilha', 'Abdômen'):
            self.assertIn(trecho, textos)
        self.assertLess(r['vet_get']['kcal'], 0)
        self.assertFalse(any(isinstance(v, float) and math.isnan(v) for v in r.values()))


if __name__ == '__main__':
    unittest.main()
