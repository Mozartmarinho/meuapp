"""Ciclo semanal do cardápio de Ipanema. Bonsucesso permanece no dia do mês."""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from nutricao_service import (  # noqa: E402
    dia_cardapio_da_data,
    dia_semana_do_slot,
    slot_ciclo_cardapio,
)


class CardapioCicloSemanaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

    @classmethod
    def tearDownClass(cls):
        cls.ctx.pop()

    def test_janeiro_2027_cai_na_semana_do_documento(self):
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 4)), 1)   # segunda, semana 1
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 6)), 3)   # quarta
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 10)), 7)  # domingo
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 11)), 8)  # segunda, semana 2
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 18)), 15)
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 25)), 22)  # churrasco
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 31)), 28)
        # 01/01 e 29/01 são a mesma sexta do ciclo
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 1)), 26)
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 29)), 26)
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 2)), slot_ciclo_cardapio(date(2027, 1, 30)))
        self.assertEqual(slot_ciclo_cardapio(date(2027, 1, 3)), slot_ciclo_cardapio(date(2027, 1, 31)))

    def test_ciclo_repete_depois_de_quatro_semanas(self):
        self.assertEqual(slot_ciclo_cardapio(date(2027, 2, 1)), 1)
        self.assertEqual(dia_semana_do_slot(1), 'Segunda')
        self.assertEqual(dia_semana_do_slot(7), 'Domingo')
        self.assertEqual(dia_semana_do_slot(22), 'Segunda')

    def test_sem_hospital_semanal_usa_o_dia_do_mes(self):
        self.assertEqual(dia_cardapio_da_data(date(2027, 1, 25)), 25)
        self.assertEqual(dia_cardapio_da_data(date(2027, 2, 1)), 1)
