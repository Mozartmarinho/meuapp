#!/usr/bin/env python3
"""Saída de extra usa produto. Não há cadastro separado de extra."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402


class ExtrasCadastroTest(unittest.TestCase):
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

    def test_menu_de_extra_nao_existe_e_aponta_para_produtos(self):
        html = self.client.get('/nutricao/produtos').get_data(as_text=True)
        self.assertIn('Cadastro de produtos', html)
        self.assertNotIn('(adicionar Extra)', html)
        self.assertNotIn('menu-extra-tag', html)
        redir = self.client.get('/nutricao/extras', follow_redirects=True)
        self.assertEqual(redir.status_code, 200)
        self.assertIn('Cadastro de produtos', redir.get_data(as_text=True))

    def test_ativo_aparece_inativo_nao(self):
        r1 = self.client.post('/nutricao/api/extras', json={
            'nome': 'Gelatina diet',
            'valor': '3,50',
            'ativo': True,
        })
        self.assertEqual(r1.status_code, 200)
        body = r1.get_json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['extra']['nome'], 'GELATINA DIET')
        self.assertEqual(body['extra']['valor'], 3.5)

        r2 = self.client.post('/nutricao/api/extras', json={
            'nome': 'Pudim',
            'valor': 4,
            'ativo': False,
        })
        self.assertEqual(r2.status_code, 200)

        ativos = self.client.get('/nutricao/api/extras?ativos=1').get_json()
        nomes = [p['nome'] for p in ativos]
        self.assertIn('GELATINA DIET', nomes)
        self.assertNotIn('PUDIM', nomes)

        eid = body['extra']['id']
        off = self.client.put(f'/nutricao/api/extras/{eid}', json={'ativo': False})
        self.assertEqual(off.status_code, 200)
        ativos = self.client.get('/nutricao/api/extras?ativos=1').get_json()
        self.assertNotIn('GELATINA DIET', [p['nome'] for p in ativos])
