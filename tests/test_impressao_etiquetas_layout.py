#!/usr/bin/env python3
"""Layout Pimaco 6080: medidas oficiais e posicionamento em mm."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from nutricao_service import (  # noqa: E402
    _posicoes_etiquetas,
    _resolver_modelo_etiqueta,
    _classificar_modelo_etiqueta,
    list_modelos_etiqueta_impressao,
    GEOMETRIA_ETIQUETA,
)


class Etiqueta6080LayoutTest(unittest.TestCase):
    def test_medidas_oficiais_6080(self):
        g = GEOMETRIA_ETIQUETA['6080']
        self.assertEqual(g['page'], 'letter')
        self.assertEqual(g['page_w'], 215.9)
        self.assertEqual(g['page_h'], 279.4)
        self.assertEqual(g['m_top'], 12.7)
        self.assertEqual(g['m_left'], 4.8)
        self.assertEqual(g['label_w'], 66.7)
        self.assertEqual(g['label_h'], 25.4)
        self.assertEqual(g['gap_x'], 3.1)
        # 3 colunas + 2 gutters + margens laterais = largura da folha
        total = g['m_left'] + 3 * g['label_w'] + 2 * g['gap_x'] + g['m_right']
        self.assertAlmostEqual(total, 215.9, places=1)

    def test_resolver_inclui_posicoes(self):
        from app import create_app
        from models import db
        app = create_app()
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        with app.app_context():
            db.create_all()
            m = _resolver_modelo_etiqueta('6080')
            self.assertEqual(m['cols'], 3)
            self.assertEqual(m['rows'], 10)
            self.assertEqual(len(m['posicoes']), 30)
            self.assertEqual(m['posicoes'][0]['top'], 12.7)
            self.assertEqual(m['posicoes'][0]['left'], 4.8)
            # 2ª coluna
            self.assertAlmostEqual(m['posicoes'][1]['left'], 4.8 + 66.7 + 3.1, places=1)
            # 2ª linha
            self.assertAlmostEqual(m['posicoes'][3]['top'], 12.7 + 25.4, places=1)
            # 3ª coluna não ultrapassa a folha
            self.assertLess(
                m['posicoes'][2]['left'] + m['label_w'],
                m['page_w'] + 0.05,
            )

    def test_rolos_e_6080_unico(self):
        from app import create_app
        from models import db
        app = create_app()
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        with app.app_context():
            db.create_all()
            self.assertEqual(_classificar_modelo_etiqueta('1 - PIMACO 6080 (7PT)'), 'pimaco_6080')
            self.assertEqual(_classificar_modelo_etiqueta('PIMACO 6080 (6PT)'), 'pimaco_6080')
            self.assertEqual(
                _classificar_modelo_etiqueta('3 - ETIQUETADORA COZINHA (50X40) - DIETA'),
                'eti_50x40',
            )
            cozinha = _resolver_modelo_etiqueta('custom_50x40')
            self.assertEqual(cozinha['nome'], 'Etiqueta 50 x 40')
            self.assertEqual(cozinha['label_w'], 50.0)
            self.assertEqual(cozinha['label_h'], 40.0)
            self.assertEqual(cozinha['por_pagina'], 1)
            self.assertEqual(cozinha['page_css'], '50mm 40mm')

            larga = _resolver_modelo_etiqueta('eti_100x50')
            self.assertEqual(larga['nome'], 'Etiqueta 100 x 50')
            self.assertEqual(larga['page_w'], 100.0)
            self.assertEqual(larga['page_h'], 50.0)
            self.assertEqual(larga['page_css'], '100mm 50mm')
            self.assertEqual(larga['recuo_esq'], 5.0)

            quadrada = _resolver_modelo_etiqueta('eti_50x50')
            self.assertEqual(quadrada['label_w'], 50.0)
            self.assertEqual(quadrada['label_h'], 50.0)

            nomes = [m['nome'] for m in list_modelos_etiqueta_impressao()['modelos']]
            self.assertEqual(nomes.count('Pimaco 6080'), 1)
            self.assertIn('Etiqueta 50 x 40', nomes)
            self.assertIn('Etiqueta 100 x 50', nomes)
            self.assertIn('Etiqueta 50 x 50', nomes)

    def test_posicoes_3x10(self):
        g = GEOMETRIA_ETIQUETA['6080']
        pos = _posicoes_etiquetas(g, 3, 10)
        self.assertEqual(len(pos), 30)
        self.assertEqual(pos[-1]['top'], round(12.7 + 9 * 25.4, 2))
        self.assertEqual(pos[-1]['left'], round(4.8 + 2 * 69.8, 2))

    def test_rolos_sem_deslocamento_folha(self):
        from app import create_app
        from models import db
        app = create_app()
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        with app.app_context():
            db.create_all()
            for mid in ('eti_50x50', 'eti_100x50', 'eti_50x40'):
                m = _resolver_modelo_etiqueta(mid)
                self.assertEqual(m['desloc_x'], 0, mid)
                self.assertEqual(m['desloc_y'], 0, mid)
            pimaco = _resolver_modelo_etiqueta('pimaco_6080')
            self.assertNotEqual(pimaco['desloc_x'], 0)

    def test_html_impressao_segue_layout_campos(self):
        from datetime import date

        from app import create_app
        from models import db
        from models_nutricao import NutMapaRefeicao
        from nutricao_service import (
            gerar_impressao_etiquetas,
            layout_etiqueta_impressao,
            salvar_config_uma,
            seed_nutricao,
        )

        app = create_app()
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        app.config['TESTING'] = True
        with app.app_context():
            db.create_all()
            seed_nutricao()
            hoje = date(2026, 12, 7)
            db.session.add(NutMapaRefeicao(
                data_refeicao=hoje,
                clinica='CTI',
                leito='05',
                nome='MARIA SOUZA',
                dieta='BRANDA',
                ativo=True,
                fl_desjejum=True,
            ))
            db.session.commit()

            salvar_config_uma({
                'layout_etiquetas': {
                    'eti_100x50': {
                        'campos': [{
                            'campo': 'nome',
                            'prefixo': 'Paciente ',
                            'x': 28,
                            'y': 42,
                            'w': 70,
                            'estilo': 'negrito',
                            'tamanho': 11,
                        }],
                    },
                    'eti_50x50': {'campos': []},
                },
            })

            client = app.test_client()
            qs = f'data={hoje.isoformat()}&horario=desjejum'

            for modelo_id in ('eti_100x50', 'eti_50x50'):
                rel = gerar_impressao_etiquetas(
                    data_ref=hoje, horario='desjejum', modelo_id=modelo_id,
                )
                self.assertIsInstance(rel['layout'], list)
                html = client.get(
                    f'/nutricao/impressao-etiquetas/imprimir?{qs}&modelo={modelo_id}',
                ).get_data(as_text=True)
                self.assertIn('class="label livre"', html, modelo_id)
                self.assertNotIn('class="grade"', html, modelo_id)
                self.assertNotIn('class="rule"', html, modelo_id)
                self.assertNotIn('>I=<', html, modelo_id)
                if modelo_id == 'eti_100x50':
                    self.assertEqual(len(rel['layout']), 1)
                    self.assertIn('<div class="eti-campo"', html)
                    self.assertIn('position:absolute', html)
                    self.assertIn('class="eti-miolo"', html)
                    self.assertIn('left:5mm', html.replace(' ', ''))
                    self.assertIn('MARIA SOUZA', html)
                else:
                    self.assertEqual(rel['layout'], [])
                    self.assertNotIn('<div class="eti-campo"', html)

            padrao = layout_etiqueta_impressao('pimaco_6180')
            self.assertGreater(len(padrao), 0)
            html_padrao = client.get(
                f'/nutricao/impressao-etiquetas/imprimir?{qs}&modelo=pimaco_6180',
            ).get_data(as_text=True)
            self.assertIn('<div class="eti-campo"', html_padrao)
            self.assertIn('position:absolute', html_padrao)
            self.assertNotIn('class="eti-miolo"', html_padrao)
            self.assertNotIn('class="grade"', html_padrao)
            self.assertNotIn('class="rule"', html_padrao)
            self.assertNotIn('>I=<', html_padrao)


if __name__ == '__main__':
    unittest.main()
