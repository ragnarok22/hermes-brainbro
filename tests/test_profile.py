import pytest


def test_profile_identity_and_routed_scope(hermes):
    assert hermes.profile.active_profile_home() == hermes.home.resolve()
    hermes.secrets.serves_routed_profile.return_value = True
    with pytest.raises(hermes.profile.ProfileError, match="No active"):
        hermes.profile.active_profile_home()
    hermes.constants.get_hermes_home_override.return_value = str(hermes.home)
    assert hermes.profile.active_profile_home() == hermes.home.resolve()
    other = hermes.home / "beta"
    other.mkdir()
    hermes.secrets.current_secret_scope_home.return_value = str(other)
    with pytest.raises(hermes.profile.ProfileError, match="mismatch"):
        hermes.profile.active_profile_home()
    hermes.constants.get_hermes_home.return_value = str(other / "missing")
    with pytest.raises(hermes.profile.ProfileError, match="Cannot resolve"):
        hermes.profile.active_profile_home()


def test_reject_shared_settings(hermes):
    assert hermes.profile.profile_settings(hermes.home).token == "fake-token"
    hermes.secrets.build_profile_secret_scope.return_value = None
    hermes.secrets.build_profile_secret_scope.side_effect = [
        {**hermes.env, "BRAINBRO_API_TOKEN": "managed-token"},
    ]
    with pytest.raises(ValueError, match="Shared or overridden"):
        hermes.profile.profile_settings(hermes.home)
    hermes.env["BRAINBRO_API_TOKEN"] = "${SHARED}"
    hermes.secrets.build_profile_secret_scope.side_effect = lambda *args, **kwargs: dict(hermes.env)
    with pytest.raises(ValueError, match="Shared or overridden"):
        hermes.profile.profile_settings(hermes.home)
    (hermes.home / ".env").symlink_to(hermes.home / "shared")
    with pytest.raises(hermes.profile.ProfileError, match="profile's own"):
        hermes.profile.profile_settings(hermes.home)
