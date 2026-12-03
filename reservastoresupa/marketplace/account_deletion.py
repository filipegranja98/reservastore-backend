from functools import partial

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotAuthenticated, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

from reservastoresupa.lojas.models import Loja
from .models import Agendamento, FotoAgendamento, Pedido
from .permissions import papel_usuario
from .serializers import StrictSerializer


class ExclusaoContaSerializer(StrictSerializer):
    senha_atual = serializers.CharField(write_only=True, trim_whitespace=False)


class ExclusaoContaView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password"

    @transaction.atomic
    def post(self, request):
        serializer = ExclusaoContaSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = get_user_model().objects.select_for_update().filter(pk=request.user.pk).first()
        if user is None:
            raise NotAuthenticated()
        if user.is_staff or user.is_superuser or papel_usuario(user) not in {"cliente", "lojista"}:
            raise PermissionDenied()
        if not user.check_password(serializer.validated_data["senha_atual"]):
            raise ValidationError({"senha_atual": "Senha atual incorreta."})

        loja = Loja.objects.select_for_update().filter(dono=user).first()
        if loja is not None:
            encerrar_loja(loja)

        agendamentos = Agendamento.objects.filter(cliente=user)
        for foto in FotoAgendamento.objects.filter(agendamento__in=agendamentos):
            excluir_arquivo_apos_commit(foto.imagem)
        agendamentos.delete()

        pedidos = Pedido.objects.filter(cliente=user)
        cancelar_pedidos_abertos(pedidos)
        pedidos.update(cliente=None, endereco={}, observacoes="")
        OutstandingToken.objects.filter(user=user).delete()
        user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def cancelar_pedidos_abertos(pedidos):
    pedidos.exclude(status__in=("entregue", "cancelado")).update(
        status="cancelado", atualizado_em=timezone.now(),
    )


def excluir_arquivo_apos_commit(arquivo):
    if arquivo:
        transaction.on_commit(partial(arquivo.storage.delete, arquivo.name), robust=True)


def encerrar_loja(loja):
    agora = timezone.now()
    cancelar_pedidos_abertos(loja.pedidos.all())
    loja.pedidos.update(instrucoes_pagamento="")
    loja.agendamentos.exclude(status__in=("concluido", "recusado", "cancelado")).update(
        status="cancelado", cancelado_por="loja", cancelado_em=agora,
        cancelamento_visto_em=None, atualizado_em=agora,
    )
    loja.agendamentos.update(mensagem_loja="", orcamento_descricao="")
    excluir_arquivo_apos_commit(loja.logo)
    for promocao in loja.promocoes.all():
        excluir_arquivo_apos_commit(promocao.imagem)
    loja.promocoes.all().delete()
    loja.areas_entrega.all().delete()
    loja.carrinho_set.all().delete()
    for produto in loja.produtos.all():
        excluir_arquivo_apos_commit(produto.imagem)
    loja.produtos.update(ativo=False, imagem=None)
    loja.produtos.exclude(pk__in=loja.agendamentos.values("servico_id")).delete()
    Loja.objects.filter(pk=loja.pk).update(
        dono=None, nome="Loja encerrada", ativa=False, aberta=False,
        email_contato="", whatsapp="", logo=None, meios_pagamento=[],
        instrucoes_pagamento="", assinatura_status="cancelada",
        assinatura_valida_ate=None, mensalidade=None,
    )
