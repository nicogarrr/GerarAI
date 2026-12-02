"""Nombre público firmado en la identidad Research OS (fase 3): se acepta el
de la sesión con firma propia ligada al nonce; se descarta cualquier otro."""

from app.core.auth import sign_username_identity, verified_username_identity

SECRET = "s" * 64


def _firma(username, nonce="n" * 16, ts="1730000000", tenant="user-a", user="user-a"):
    return sign_username_identity(
        SECRET, tenant_id=tenant, user_id=user, timestamp=ts, nonce=nonce, username=username
    )


def test_username_firmado_se_acepta_normalizado():
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce="n" * 16, username_header="  Inversor_1 ", signature=_firma("inversor_1"),
    ) == "inversor_1"


def test_username_con_firma_ajena_se_descarta():
    firma_de_otro = _firma("inversor_1", tenant="user-b", user="user-b")
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce="n" * 16, username_header="inversor_1", signature=firma_de_otro,
    ) is None


def test_username_sin_cabecera_nonce_o_firma_se_descarta():
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce=None, username_header="inversor_1", signature=_firma("inversor_1"),
    ) is None
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce="n" * 16, username_header=None, signature=_firma("inversor_1"),
    ) is None
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce="n" * 16, username_header="inversor_1", signature=None,
    ) is None


def test_username_malformado_o_firma_no_hex_se_descarta():
    for malo in ("ab", "con espacios", "x" * 21, "con-guion", "@arroba"):
        assert verified_username_identity(
            SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
            nonce="n" * 16, username_header=malo, signature=_firma(malo),
        ) is None
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce="n" * 16, username_header="inversor_1", signature="zz" * 32,
    ) is None
