#!/usr/bin/env python3
"""Campos novos do Sollus Access no cadastro de pessoas (nascimento, sexo, etc.)."""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_acesso import AcessoPessoa  # noqa: E402
from routes_acesso import _apply_pessoa_fields  # noqa: E402
import importar_sollus_acesso as imp  # noqa: E402


class CamposSollusTest(unittest.TestCase):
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

    def test_salva_nascimento_e_sexo(self):
        p = AcessoPessoa(matricula='T1', nome='TESTE')
        db.session.add(p)
        _apply_pessoa_fields(p, {'data_nascimento': '1990-05-04', 'sexo': 'f'})
        db.session.commit()
        self.assertEqual(p.data_nascimento, date(1990, 5, 4))
        self.assertEqual(p.sexo, 'F')
        d = p.to_dict()
        self.assertEqual(d['data_nascimento'], '1990-05-04')
        self.assertEqual(d['sexo'], 'F')
        self.assertFalse(d['aprovacao_pendente'])

    def test_limpa_valores_invalidos(self):
        p = AcessoPessoa(matricula='T2', nome='TESTE 2', sexo='M', data_nascimento=date(2000, 1, 1))
        db.session.add(p)
        _apply_pessoa_fields(p, {'data_nascimento': '', 'sexo': 'X'})
        db.session.commit()
        self.assertIsNone(p.data_nascimento)
        self.assertIsNone(p.sexo)

    def test_int_or_none_do_importador(self):
        self.assertEqual(imp._int_or_none('7'), 7)
        self.assertIsNone(imp._int_or_none(''))
        self.assertIsNone(imp._int_or_none(None))
        self.assertIsNone(imp._int_or_none('abc'))


if __name__ == '__main__':
    unittest.main()
