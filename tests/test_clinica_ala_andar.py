#!/usr/bin/env python3
"""Ala e andar no cadastro de clínica e no filtro do mapa de produção."""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import (  # noqa: E402
    NutAla, NutAndar, NutClinica, NutEnfermaria, NutLeito, NutMapaRefeicao,
)
from nutricao_service import (  # noqa: E402
    definir_locais_clinica,
    gerar_impressao_etiquetas,
    gerar_impressao_mapa,
    listar_linhas_mapa_uma,
    montar_grade_leitos_mapa,
    nomes_clinicas_por_local,
    totalizacao_dietas_refeicoes,
    totalizar_mapa_uma,
)


class ClinicaAlaAndarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def setUp(self):
        db.session.query(NutMapaRefeicao).delete()
        db.session.query(NutLeito).delete()
        for clinica in NutClinica.query.all():
            clinica.alas = []
            clinica.andares = []
            clinica.enfermarias = []
        db.session.commit()
        NutClinica.query.delete()
        NutEnfermaria.query.delete()
        NutAla.query.delete()
        NutAndar.query.delete()
        db.session.commit()

    def _clinica_com_leitos(self, nome, ala, andar):
        clinica = NutClinica(nome=nome, ativo=True)
        enf = NutEnfermaria(nome=f'Enf {nome}', ativo=True)
        db.session.add_all([clinica, enf])
        db.session.flush()
        clinica.enfermarias.append(enf)
        db.session.add(NutLeito(
            enfermaria_id=enf.id, numero=1, nome='01', ativo=True,
        ))
        definir_locais_clinica(clinica, alas=[ala], andares=[andar])
        db.session.commit()
        return clinica

    def test_cadastra_reusa_e_filtra_por_ala_e_andar(self):
        cm = self._clinica_com_leitos('CLINICA MEDICA', 'A', '2')
        self._clinica_com_leitos('PEDIATRIA', 'B', '3')
        self.assertEqual(NutAla.query.count(), 2)
        self.assertEqual([a.nome for a in cm.alas], ['A'])

        definir_locais_clinica(cm, alas=['a', 'A'])
        db.session.commit()
        self.assertEqual(NutAla.query.count(), 2)
        self.assertEqual(cm.to_dict()['alas'], ['A'])

        self.assertEqual(nomes_clinicas_por_local(ala='A'), ['CLINICA MEDICA'])
        self.assertEqual(
            nomes_clinicas_por_local(ala='B', andar='3'),
            ['PEDIATRIA'],
        )
        self.assertIsNone(nomes_clinicas_por_local())
        self.assertEqual(nomes_clinicas_por_local(ala='Z'), [])

        grade = montar_grade_leitos_mapa(
            date.today(),
            clinica_nomes=nomes_clinicas_por_local(andar='2'),
        )
        self.assertEqual([s['clinica'] for s in grade], ['CLINICA MEDICA'])
        self.assertEqual(grade[0]['ala'], 'A')
        self.assertEqual(grade[0]['andar'], '2')

    def test_uma_respeita_ala_e_andar_da_clinica(self):
        self._clinica_com_leitos('CLINICA MEDICA', 'A', '2')
        self._clinica_com_leitos('PEDIATRIA', 'B', '3')
        hoje = date.today()
        db.session.add_all([
            NutMapaRefeicao(
                data_refeicao=hoje, nome='NO ANDAR 2', clinica='CLINICA MEDICA',
                enfermaria='Enf CLINICA MEDICA', leito='01',
                suplementos='ENSURE', ativo=True,
            ),
            NutMapaRefeicao(
                data_refeicao=hoje, nome='NA ALA B', clinica='PEDIATRIA',
                enfermaria='Enf PEDIATRIA', leito='01',
                enteral='FREBINI', ativo=True,
            ),
        ])
        db.session.commit()

        nomes = [
            linha['nome']
            for linha in listar_linhas_mapa_uma(
                hoje, clinicas_nomes=nomes_clinicas_por_local(ala='A', andar='2'),
            )
        ]
        self.assertEqual(nomes, ['NO ANDAR 2'])
        self.assertEqual(
            listar_linhas_mapa_uma(hoje, clinicas_nomes=[]),
            [],
        )

    def test_api_salva_na_criacao_e_nao_apaga_no_toggle(self):
        criado = self.client.post('/nutricao/api/clinicas', json={
            'nome': 'ONCOLOGIA',
            'ativo': True,
            'alas': ['A', ' a '],
            'andares': ['4'],
        })
        self.assertEqual(criado.status_code, 200)
        payload = criado.get_json()
        self.assertTrue(payload.get('ok'))
        self.assertEqual(payload['clinica']['alas'], ['A'])
        self.assertEqual(payload['clinica']['andares'], ['4'])
        cid = payload['id']

        pagina = self.client.get('/nutricao/clinicas')
        html = pagina.get_data(as_text=True)
        self.assertIn('>Ala<', html)
        self.assertIn('>Andar<', html)
        self.assertIn('Adicionar', html)
        self.assertIn('ONCOLOGIA', html)

        mapa = self.client.get('/nutricao')
        mapa_html = mapa.get_data(as_text=True)
        self.assertIn('id="filtroAla"', mapa_html)
        self.assertIn('id="filtroAndar"', mapa_html)
        self.assertIn('>A<', mapa_html)
        self.assertIn('>4<', mapa_html)

        toggle = self.client.put(f'/nutricao/api/clinicas/{cid}', json={'ativo': False})
        self.assertEqual(toggle.status_code, 200)
        row = NutClinica.query.get(cid)
        self.assertFalse(row.ativo)
        self.assertEqual([a.nome for a in row.alas], ['A'])
        self.assertEqual([a.nome for a in row.andares], ['4'])

        editado = self.client.put(f'/nutricao/api/clinicas/{cid}', json={
            'alas': ['C'],
            'andares': [],
        })
        self.assertEqual(editado.status_code, 200)
        db.session.refresh(row)
        self.assertEqual([a.nome for a in row.alas], ['C'])
        self.assertEqual(list(row.andares), [])

    def test_impressoes_filtram_por_ala_e_andar(self):
        self._clinica_com_leitos('CLINICA MEDICA', 'A', '2')
        self._clinica_com_leitos('PEDIATRIA', 'B', '3')
        hoje = date.today()
        db.session.add_all([
            NutMapaRefeicao(
                data_refeicao=hoje, nome='NO ANDAR 2', clinica='CLINICA MEDICA',
                enfermaria='Enf CLINICA MEDICA', leito='01', dieta='BRANDA',
                suplementos='ENSURE', fl_desjejum=True, fl_almoco=True, ativo=True,
            ),
            NutMapaRefeicao(
                data_refeicao=hoje, nome='NA ALA B', clinica='PEDIATRIA',
                enfermaria='Enf PEDIATRIA', leito='01', dieta='BRANDA',
                suplementos='ENSURE', fl_desjejum=True, fl_almoco=True, ativo=True,
            ),
        ])
        db.session.commit()

        paginas = [
            '/nutricao/relatorio-mapa-uma',
            '/nutricao/impressao-etiquetas',
            '/nutricao/impressao-mapa',
            '/nutricao/impressao-mapa-distribuicao',
            '/nutricao/totalizacao-dietas-refeicoes',
            '/nutricao/totalizacao-substituicoes',
            '/nutricao/totalizacao-consumo',
            '/nutricao/totalizacao-pratos-dietas',
            '/nutricao/cardapio-servido',
        ]
        for url in paginas:
            html = self.client.get(url).get_data(as_text=True)
            self.assertIn('id="fAla"', html, url)
            self.assertIn('id="fAndar"', html, url)
            self.assertIn('>A<', html, url)
            self.assertIn('>2<', html, url)

        uma = totalizar_mapa_uma(hoje, categoria='suplementos', ala='A', andar='2')
        nomes_uma = [ln['nome'] for g in uma['grupos'] for ln in g['linhas']]
        self.assertEqual(nomes_uma, ['NO ANDAR 2'])
        self.assertIn('Ala A', uma['filtro_nome'])
        self.assertIn('Andar 2', uma['filtro_nome'])

        etiquetas = gerar_impressao_etiquetas(hoje, horario='desjejum', ala='B')
        self.assertEqual([e['nome'] for e in etiquetas['etiquetas']], ['NA ALA B'])

        mapa = gerar_impressao_mapa(hoje, hoje, ala='A')
        self.assertEqual([l['nome'] for l in mapa['linhas']], ['NO ANDAR 2'])
        self.assertIn('Ala A', mapa['clinica_label'])

        tot = totalizacao_dietas_refeicoes(hoje, horarios=['almoco'], andar='3')
        colunas = [
            c['label']
            for bloco in tot['blocos']
            for tabela in bloco['tabelas']
            for c in tabela['colunas']
        ]
        self.assertEqual(colunas, ['PEDIATRIA'])
        self.assertIn('Andar 3', tot['filtros_label'])

        vazio = self.client.get(
            f'/nutricao/impressao-etiquetas/imprimir?data={hoje.isoformat()}&horario=desjejum&ala=Z'
        )
        self.assertEqual(vazio.status_code, 200)
        self.assertNotIn('NO ANDAR 2', vazio.get_data(as_text=True))
        self.assertNotIn('NA ALA B', vazio.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
