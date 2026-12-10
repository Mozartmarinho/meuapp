#!/usr/bin/env python3
"""Exclusão de usuários no cadastro de Acessos."""
import os
import re
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import ChamadoTecnico, Cliente, PermissaoMenu, Usuario, db  # noqa: E402
from password_utils import generate_password_hash  # noqa: E402


class ExcluirAcessoTest(unittest.TestCase):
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
        PermissaoMenu.query.delete()
        ChamadoTecnico.query.delete()
        Usuario.query.delete()
        db.session.commit()
        self.admin = Usuario(
            nome='Mozart Admin',
            email='admin@example.com',
            senha=generate_password_hash('x'),
            is_master=True,
            perm_acesso=True,
            ativo=True,
        )
        db.session.add(self.admin)
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['user_id'] = self.admin.id
            sess['user_name'] = self.admin.nome

    def _operador(self, email='op@example.com'):
        user = Usuario(
            nome='Operador Teste',
            email=email,
            senha=generate_password_hash('x'),
            is_master=False,
            tipo='operador',
            ativo=True,
        )
        db.session.add(user)
        db.session.commit()
        return user

    def test_lista_tem_icone_lixeira(self):
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('data-excluir-acesso', html)
        self.assertIn('fa-trash', html)
        self.assertIn('/acessos/0/excluir', html)

    def test_desativa_usuario_e_mantem_vinculos(self):
        alvo = self._operador()
        db.session.add(ChamadoTecnico(
            nome='Operador Teste',
            email=alvo.email,
            usuario_id=alvo.id,
            ativo=True,
        ))
        db.session.add(PermissaoMenu(
            usuario_id=alvo.id,
            sistema='chamados',
            menu_key='dashboard',
            permitido=True,
        ))
        db.session.commit()
        tid = ChamadoTecnico.query.filter_by(email=alvo.email).first().id
        uid = alvo.id
        resp = self.client.post(
            f'/acessos/{uid}/excluir',
            headers={'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data['ok'])
        salvo = Usuario.query.get(uid)
        self.assertIsNotNone(salvo)
        self.assertFalse(salvo.ativo)
        tec = ChamadoTecnico.query.get(tid)
        self.assertIsNotNone(tec)
        self.assertEqual(tec.usuario_id, uid)
        self.assertEqual(PermissaoMenu.query.filter_by(usuario_id=uid).count(), 1)
        home = self.client.get('/').get_data(as_text=True)
        self.assertNotIn(f'data-id="{uid}"', home)
        self.assertIn('id="acessos-visao"', home)
        self.assertIn('Desativados', home)
        lista = self.client.get('/acessos?visao=desativados')
        self.assertEqual(lista.status_code, 200)
        self.assertIn(alvo.nome, lista.get_data(as_text=True))
        reativado = self.client.post(
            f'/acessos/{uid}/reativar',
            headers={'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
        )
        self.assertEqual(reativado.status_code, 200)
        self.assertTrue(reativado.get_json()['ok'])
        self.assertTrue(Usuario.query.get(uid).ativo)

    def test_submenu_nutricao_pode_ser_negado(self):
        from permissions_sistemas import SISTEMAS
        chaves = [item[0] for item in SISTEMAS['nutricao']['menus']]
        self.assertIn('cadastro_pacientes', chaves)
        self.assertIn('cadastro_uma_formula', chaves)
        self.assertIn('impressao_mapa', chaves)
        self.assertIn('faturamento_valores', chaves)
        alvo = self._operador('nutri-perm@example.com')
        alvo.perm_nutricao = True
        alvo.cliente_todos = True
        db.session.add(PermissaoMenu(
            usuario_id=alvo.id,
            sistema='nutricao',
            menu_key='cadastro',
            permitido=False,
        ))
        db.session.add(PermissaoMenu(
            usuario_id=alvo.id,
            sistema='nutricao',
            menu_key='mapa_refeicoes',
            permitido=True,
        ))
        db.session.commit()
        self.assertFalse(alvo.tem_menu('nutricao', 'cadastro_pacientes'))
        self.assertFalse(alvo.tem_menu('nutricao', 'cadastro_etiquetas'))
        self.assertTrue(alvo.tem_menu('nutricao', 'mapa_refeicoes'))
        with self.client.session_transaction() as sess:
            sess['user_id'] = alvo.id
            sess['user_name'] = alvo.nome
        resp = self.client.get('/nutricao/pacientes')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/nutricao', resp.headers.get('Location', ''))

    def test_nao_exclui_master(self):
        resp = self.client.post(
            f'/acessos/{self.admin.id}/excluir',
            headers={'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertFalse(data['ok'])
        self.assertIsNotNone(Usuario.query.get(self.admin.id))

    def test_nao_exclui_a_si_mesmo(self):
        op = self._operador()
        op.perm_acesso = True
        db.session.commit()
        with self.client.session_transaction() as sess:
            sess['user_id'] = op.id
            sess['user_name'] = op.nome
        resp = self.client.post(
            f'/acessos/{op.id}/excluir',
            headers={'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()['ok'])
        self.assertIsNotNone(Usuario.query.get(op.id))

    def test_painel_acesso_tem_filtro_e_escopo(self):
        home = self.client.get('/').get_data(as_text=True)
        self.assertIn('id="acessos-filtro-cliente"', home)
        self.assertIn('Filtrar por cliente', home)
        self.assertIn('id="acesso-somente-nutricao"', home)
        self.assertIn('Somente nutrição e portal', home)
        self.assertIn('col-pesagem">Pesagem</th>', home)
        self.assertIn('name="sistema_chamados"', home)

    def test_escopo_nutricao_portal_fica_ativo_na_hora(self):
        cli = Cliente(nome='Hospital Teste', habilitado_nutricao=True)
        db.session.add(cli)
        db.session.commit()
        headers = {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}
        base = {
            'nome': 'Portal Nutri',
            'email': 'portal.nutri@example.com',
            'senha': '123456',
            'ativo': 'on',
            'somente_nutricao_portal': 'on',
            'cliente_id': str(cli.id),
            'sistema_nutricao': 'on',
            'sistema_portal': 'on',
            'sistema_chamados': 'on',
            'sistema_pesagem': 'on',
            'menu_nutricao_estoque': 'on',
            'menu_portal_alterar_senha': 'on',
        }
        resp = self.client.post('/acessos/novo', data=base, headers=headers)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        data = resp.get_json()
        self.assertTrue(data['ok'])
        user = Usuario.query.filter_by(email='portal.nutri@example.com').one()
        self.assertTrue(user.somente_nutricao_portal)
        self.assertEqual(user.cliente_id, cli.id)
        self.assertTrue(user.tem_sistema('nutricao'))
        self.assertTrue(user.tem_sistema('portal'))
        self.assertTrue(user.tem_menu('nutricao', 'estoque'))
        self.assertTrue(user.tem_menu('portal', 'alterar_senha'))
        self.assertFalse(user.tem_sistema('chamados'))
        self.assertFalse(user.tem_sistema('pesagem'))
        self.assertFalse(user.tem_sistema('logistica'))
        self.assertFalse(user.tem_sistema('acesso'))
        self.assertFalse(user.perm_chamados)

        sem_cliente = dict(base)
        sem_cliente['email'] = 'sem.cliente@example.com'
        sem_cliente['nome'] = 'Sem cliente'
        sem_cliente['cliente_id'] = ''
        sem_cliente['menu_portal_acessos'] = 'on'
        resp2 = self.client.post('/acessos/novo', data=sem_cliente, headers=headers)
        self.assertEqual(resp2.status_code, 200, resp2.get_data(as_text=True))
        aberto = Usuario.query.filter_by(email='sem.cliente@example.com').one()
        self.assertTrue(aberto.somente_nutricao_portal)
        self.assertIsNone(aberto.cliente_id)
        self.assertTrue(aberto.escopo_somente_nutricao_portal())
        self.assertFalse(aberto.tem_sistema('chamados'))
        self.assertFalse(aberto.tem_sistema('pesagem'))
        self.assertFalse(aberto.tem_sistema('acesso'))
        self.assertFalse(aberto.tem_sistema('logistica'))
        self.assertTrue(aberto.tem_sistema('nutricao'))
        self.assertTrue(aberto.tem_sistema('portal'))

        with self.client.session_transaction() as sess:
            sess['user_id'] = aberto.id
            sess['user_name'] = aberto.nome
        home_aberto = self.client.get('/').get_data(as_text=True)
        self.assertNotIn('Sistema de Gestão de Chamados', home_aberto)
        self.assertNotIn('Sistema de Controle de Pesagem', home_aberto)
        self.assertNotIn('Sistema de Controle de Acesso', home_aberto)
        self.assertNotIn('Sistema de Controle de Logística', home_aberto)
        self.assertIn('Sistema Nutrição Hospitalar', home_aberto)
        self.assertIn('Permissões do Sistema Nutrição Hospitalar', home_aberto)
        self.assertNotIn('name="sistema_chamados"', home_aberto)
        self.assertNotIn('<th class="col-chamados">', home_aberto)
        self.assertNotIn('<th>Pesagem</th>', home_aberto)

    def test_escopo_trava_hospital_e_filtro(self):
        ipanema = Cliente(nome='Hospital Federal de Ipanema', habilitado_nutricao=True)
        outro = Cliente(nome='Hospital Federal de Bonsucesso', habilitado_nutricao=True)
        db.session.add_all([ipanema, outro])
        db.session.commit()
        gestor = Usuario(
            nome='Gestor Ipanema',
            email='gestor.ipanema@example.com',
            senha=generate_password_hash('x'),
            tipo='operador',
            ativo=True,
            perm_portal=True,
            perm_nutricao=True,
            somente_nutricao_portal=True,
            cliente_id=ipanema.id,
        )
        vizinho = Usuario(
            nome='Vizinho Bonsucesso',
            email='vizinho.bonsucesso@example.com',
            senha=generate_password_hash('x'),
            ativo=True,
            cliente_id=outro.id,
        )
        colega = Usuario(
            nome='Colega Ipanema',
            email='colega.ipanema@example.com',
            senha=generate_password_hash('x'),
            ativo=True,
            cliente_id=ipanema.id,
        )
        db.session.add_all([gestor, vizinho, colega])
        db.session.flush()
        db.session.add(PermissaoMenu(
            usuario_id=gestor.id,
            sistema='portal',
            menu_key='acessos',
            permitido=True,
        ))
        db.session.commit()

        with self.client.session_transaction() as sess:
            sess['user_id'] = gestor.id
            sess['user_name'] = gestor.nome
        home = self.client.get('/').get_data(as_text=True)
        filtro = re.search(r'<select id="acessos-filtro-cliente".*?</select>', home, re.S)
        self.assertIsNotNone(filtro)
        filtro_html = filtro.group(0)
        self.assertIn(f'data-cliente-fixo="{ipanema.id}"', filtro_html)
        self.assertIn('disabled', filtro_html)
        self.assertIn('Hospital Federal de Ipanema', filtro_html)
        self.assertNotIn('Bonsucesso', filtro_html)
        self.assertNotIn('Filtrar por cliente', filtro_html)
        self.assertIn('Colega Ipanema', home)
        self.assertNotIn('Vizinho Bonsucesso', home)
        self.assertIn(f'id="acesso-cliente-fixo" value="{ipanema.id}"', home)
        tabela = re.search(r'<table class="acessos-table">.*?</table>', home, re.S)
        self.assertIsNotNone(tabela)
        html_tab = tabela.group(0)
        self.assertIn('>Nutrição<', html_tab)
        self.assertNotIn('Chamados', html_tab)
        self.assertNotIn('Pesagem', html_tab)
        self.assertNotIn('Logística', html_tab)
        self.assertNotIn('>Acesso<', html_tab)
        formulario = re.search(r'id="form-acesso".*?</form>', home, re.S)
        self.assertIsNotNone(formulario)
        html_form = formulario.group(0)
        self.assertNotIn('name="sistema_chamados"', html_form)
        self.assertNotIn('name="sistema_pesagem"', html_form)
        self.assertNotIn('name="sistema_acesso"', html_form)
        self.assertNotIn('name="sistema_logistica"', html_form)
        self.assertIn('name="sistema_nutricao"', html_form)
        self.assertIn('Sistema Nutrição Hospitalar', home)
        self.assertIn('Mapa de Refeições Pacientes', home)
        self.assertNotIn('Sistema de Gestão de Chamados', home)
        self.assertNotIn('Sistema de Controle de Pesagem', home)
        self.assertNotIn('Sistema de Controle de Logística', home)
        self.assertNotIn('Sistema de Controle de Acesso', home)
        self.assertIn('Permissões do Sistema Nutrição Hospitalar', home)

        headers = {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}
        resp = self.client.post('/acessos/novo', data={
            'nome': 'Novo no hospital',
            'email': 'novo.hospital@example.com',
            'senha': '123456',
            'ativo': 'on',
            'cliente_id': str(outro.id),
            'somente_nutricao_portal': 'on',
            'sistema_nutricao': 'on',
            'sistema_portal': 'on',
        }, headers=headers)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        novo = Usuario.query.filter_by(email='novo.hospital@example.com').one()
        self.assertEqual(novo.cliente_id, ipanema.id)
        self.assertFalse(novo.cliente_todos)

        resp_outro = self.client.post(
            f'/acessos/{vizinho.id}/editar',
            data={'nome': vizinho.nome, 'email': vizinho.email, 'cliente_id': str(ipanema.id)},
            headers=headers,
        )
        self.assertEqual(resp_outro.status_code, 403)
        self.assertEqual(Usuario.query.get(vizinho.id).cliente_id, outro.id)

        resp_colega = self.client.post(
            f'/acessos/{colega.id}/editar',
            data={
                'nome': 'Colega Ipanema',
                'email': colega.email,
                'cliente_id': 'todos',
                'ativo': 'on',
            },
            headers=headers,
        )
        self.assertEqual(resp_colega.status_code, 200, resp_colega.get_data(as_text=True))
        db.session.refresh(colega)
        self.assertEqual(colega.cliente_id, ipanema.id)
        self.assertFalse(colega.cliente_todos)

    def test_gestor_nutricao_so_concede_itens_da_nutricao(self):
        ipanema = Cliente(nome='Hospital Federal de Ipanema', habilitado_nutricao=True)
        db.session.add(ipanema)
        db.session.commit()
        gestor = Usuario(
            nome='Gestor Ipanema',
            email='gestor.concede@example.com',
            senha=generate_password_hash('x'),
            tipo='operador',
            ativo=True,
            perm_portal=True,
            perm_nutricao=True,
            somente_nutricao_portal=True,
            cliente_id=ipanema.id,
        )
        colega = Usuario(
            nome='Colega Perm',
            email='colega.perm@example.com',
            senha=generate_password_hash('x'),
            ativo=True,
            perm_chamados=True,
            perm_pesagem=True,
            perm_portal=True,
            perm_nutricao=True,
            setor='Recepção',
            cliente_id=ipanema.id,
        )
        db.session.add_all([gestor, colega])
        db.session.flush()
        db.session.add(PermissaoMenu(
            usuario_id=gestor.id, sistema='portal', menu_key='acessos', permitido=True,
        ))
        db.session.add(PermissaoMenu(
            usuario_id=colega.id, sistema='portal', menu_key='alterar_senha', permitido=True,
        ))
        db.session.commit()

        with self.client.session_transaction() as sess:
            sess['user_id'] = gestor.id
            sess['user_name'] = gestor.nome

        pesagem = self.client.get('/pesagem')
        self.assertEqual(pesagem.status_code, 302)
        self.assertNotIn('/pesagem', pesagem.headers.get('Location', ''))

        headers = {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}
        resp = self.client.post(f'/acessos/{colega.id}/editar', data={
            'nome': colega.nome,
            'email': colega.email,
            'ativo': 'on',
            'cliente_id': str(ipanema.id),
            'setor_nutricao': 'Nutricionista Clínica',
            'sistema_nutricao': 'on',
            'sistema_chamados': 'on',
            'sistema_pesagem': 'on',
            'sistema_acesso': 'on',
            'sistema_logistica': 'on',
            'sistema_portal': 'on',
            'menu_nutricao_estoque': 'on',
            'menu_nutricao_mapa_refeicoes': 'on',
            'menu_portal_configuracoes': 'on',
        }, headers=headers)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        db.session.refresh(colega)
        self.assertTrue(colega.somente_nutricao_portal)
        self.assertEqual(colega.cliente_id, ipanema.id)
        self.assertEqual(colega.setor, 'Recepção')
        self.assertEqual(colega.setor_nutricao, 'Nutricionista Clínica')
        self.assertTrue(colega.tem_sistema('nutricao'))
        self.assertTrue(colega.tem_menu('nutricao', 'estoque'))
        self.assertTrue(colega.tem_menu('nutricao', 'mapa_refeicoes'))
        self.assertFalse(colega.tem_sistema('chamados'))
        self.assertFalse(colega.tem_sistema('pesagem'))
        self.assertFalse(colega.tem_sistema('acesso'))
        self.assertFalse(colega.tem_sistema('logistica'))
        self.assertTrue(colega.perm_portal)
        self.assertTrue(colega.tem_menu('portal', 'alterar_senha'))
        self.assertIsNone(colega.menus.filter_by(sistema='portal', menu_key='configuracoes').first())
        self.assertFalse(colega.tem_menu('chamados', 'dashboard'))


if __name__ == '__main__':
    unittest.main()
