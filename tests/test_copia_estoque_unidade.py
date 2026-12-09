#!/usr/bin/env python3
"""Estoque leva o nome do hospital e a cópia do cadastro não mistura saldo."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import Cliente, Usuario, db  # noqa: E402
from models_nutricao import NutEstoqueLocal, NutGrupoProduto, NutProduto, NutUnidadeMedida  # noqa: E402
from nutricao_service import copiar_cadastro_estoque_produtos  # noqa: E402
from nutricao_tenant import HFB_NOME, HFI_NOME  # noqa: E402


class CopiaEstoqueUnidadeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()
        cls.client = cls.app.test_client()

        cls.hfb = Cliente(nome=HFB_NOME, ativo=True, habilitado_nutricao=True)
        cls.ipanema = Cliente(nome=HFI_NOME, ativo=True, habilitado_nutricao=True)
        db.session.add_all([cls.hfb, cls.ipanema])
        db.session.flush()

        cls.estoque = NutEstoqueLocal(nome='MATRIZ', ativo=True, cliente_id=cls.hfb.id)
        cls.lactario = NutEstoqueLocal(nome='LACTÁRIO', ativo=True, cliente_id=cls.hfb.id)
        db.session.add_all([cls.estoque, cls.lactario])
        db.session.flush()
        grupo = NutGrupoProduto(nome='BEBIDAS', ativo=True, cliente_id=cls.hfb.id)
        db.session.add(grupo)
        db.session.flush()
        db.session.add(NutUnidadeMedida(
            cliente_id=cls.hfb.id, codigo='UN', descricao='UNIDADE', ativo=True,
        ))
        db.session.add(NutProduto(
            cliente_id=cls.hfb.id, estoque_id=cls.estoque.id, grupo_id=grupo.id,
            codigo='AGU200', descricao='AGUA MINERAL 200 ML', quantidade=48,
            unidade='UN', preco_medio=1.5, ult_preco=1.8, quant_min=10, ativo=True,
        ))
        db.session.add(NutProduto(
            cliente_id=cls.hfb.id, estoque_id=cls.lactario.id, grupo_id=grupo.id,
            codigo='LEITE', descricao='LEITE', quantidade=12, unidade='L', ativo=True,
        ))
        cls.user = Usuario(
            nome='Nutri Ipanema',
            email='nutri.ipanema.estoque@test.local',
            senha='x',
            ativo=True,
            is_master=False,
            tipo='operador',
            cliente_id=cls.ipanema.id,
            cliente_todos=False,
            perm_nutricao=True,
        )
        db.session.add(cls.user)
        db.session.commit()

    def setUp(self):
        with self.client.session_transaction() as sess:
            sess['user_id'] = self.user.id

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def test_copia_so_cadastro_e_estoque_com_nome_do_hospital(self):
        resumo = copiar_cadastro_estoque_produtos(HFB_NOME, HFI_NOME)
        self.assertEqual(resumo['produtos_copiados'], 2)
        self.assertEqual(resumo['estoque'], HFI_NOME)

        db.session.refresh(self.estoque)
        self.assertEqual(self.estoque.nome, HFB_NOME)
        origem = NutProduto.query.filter_by(cliente_id=self.hfb.id, codigo='AGU200').one()
        self.assertEqual(origem.quantidade, 48)

        destino = NutProduto.query.filter_by(cliente_id=self.ipanema.id, codigo='AGU200').one()
        self.assertEqual(destino.quantidade, 0)
        self.assertEqual(destino.preco_medio, 1.5)
        self.assertEqual(destino.estoque.nome, HFI_NOME)
        self.assertNotEqual(destino.estoque_id, origem.estoque_id)

        leite = NutProduto.query.filter_by(cliente_id=self.ipanema.id, codigo='LEITE').one()
        self.assertEqual(leite.quantidade, 0)
        self.assertEqual(leite.estoque.nome, 'LACTÁRIO')
        self.assertIsNotNone(NutUnidadeMedida.query.filter_by(cliente_id=self.ipanema.id, codigo='UN').first())

        de_novo = copiar_cadastro_estoque_produtos(HFB_NOME, HFI_NOME)
        self.assertEqual(de_novo['produtos_copiados'], 0)
        self.assertEqual(NutProduto.query.filter_by(cliente_id=self.ipanema.id).count(), 2)

    def test_tela_do_ipanema_mostra_o_nome_do_hospital(self):
        pagina = self.client.get('/nutricao/produtos')
        self.assertEqual(pagina.status_code, 200)
        html = pagina.get_data(as_text=True)
        self.assertIn(HFI_NOME, html)
        self.assertNotIn(HFB_NOME, html)
        self.assertIn('Alterar nome do estoque', html)
        self.assertIn('Cadastrar estoque', html)
        self.assertNotIn('(adicionar Extra)', html)

        criado = self.client.post('/nutricao/api/estoques', json={'nome': 'Filial teste', 'ativo': True})
        self.assertEqual(criado.status_code, 200)
        eid = criado.get_json()['id']
        self.assertEqual(NutEstoqueLocal.query.get(eid).cliente_id, self.ipanema.id)
        alterado = self.client.put(f'/nutricao/api/estoques/{eid}', json={'nome': 'ALMOXARIFADO IPANEMA'})
        self.assertEqual(alterado.status_code, 200)
        self.assertEqual(alterado.get_json()['estoque']['nome'], 'ALMOXARIFADO IPANEMA')
        origem = NutProduto.query.filter_by(cliente_id=self.hfb.id, codigo='AGU200').one()
        self.assertEqual(origem.quantidade, 48)
