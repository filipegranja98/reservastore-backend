from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

from reservastoresupa.lojas.models import Loja
from .models import Endereco, Pedido


class ExclusaoContaTests(APITestCase):
    senha = "senha-de-teste-2026"

    def setUp(self):
        users = get_user_model().objects
        self.usuario = users.create_user(username="cliente", password=self.senha)
        self.lojista = users.create_user(username="lojista", password=self.senha)
        self.loja = Loja.objects.create(
            dono=self.lojista, nome="Mercado", whatsapp="85999999999",
            ativa=True, aberta=True,
        )
        self.pedido = Pedido.objects.create(
            cliente=self.usuario, loja=self.loja, endereco={"telefone": "85999999991"},
            observacoes="Chamar Ana", subtotal=10, taxa_entrega=0, total=10,
        )
        self.url = reverse("excluir-conta")

    def test_requer_sessao_e_senha(self):
        self.assertEqual(self.client.post(self.url, {"senha_atual": self.senha}).status_code, 401)
        self.client.force_authenticate(self.usuario)
        self.assertEqual(self.client.post(self.url, {"senha_atual": "errada"}).status_code, 400)
        self.assertTrue(get_user_model().objects.filter(pk=self.usuario.pk).exists())

    def test_cliente_perde_conta_e_pedido_perde_dados_pessoais(self):
        Endereco.objects.create(cliente=self.usuario, destinatario="Ana")
        self.client.force_authenticate(self.usuario)
        self.assertEqual(self.client.post(self.url, {"senha_atual": self.senha}).status_code, 204)
        self.assertFalse(get_user_model().objects.filter(pk=self.usuario.pk).exists())
        self.assertFalse(Endereco.objects.filter(cliente_id=self.usuario.pk).exists())
        self.pedido.refresh_from_db()
        self.assertIsNone(self.pedido.cliente_id)
        self.assertEqual(self.pedido.endereco, {})
        self.assertEqual(self.pedido.observacoes, "")
        self.assertEqual(self.pedido.status, "cancelado")

    def test_lojista_exclui_conta_e_encerra_loja_preservando_pedido_do_cliente(self):
        self.client.force_authenticate(self.lojista)
        self.assertEqual(self.client.post(self.url, {"senha_atual": self.senha}).status_code, 204)
        self.assertFalse(get_user_model().objects.filter(pk=self.lojista.pk).exists())
        self.loja.refresh_from_db()
        self.assertIsNone(self.loja.dono_id)
        self.assertFalse(self.loja.ativa)
        self.assertFalse(self.loja.aberta)
        self.assertEqual(self.loja.whatsapp, "")
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.cliente_id, self.usuario.pk)
        self.assertEqual(self.pedido.status, "cancelado")
