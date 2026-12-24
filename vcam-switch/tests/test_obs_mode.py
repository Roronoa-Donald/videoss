"""Tests du contrôleur hybride OBS WebSocket v5 (avec client mocké)."""

from __future__ import annotations

from types import SimpleNamespace

from vcam.config import AppConfig
from vcam.obs_mode import ObsModeController


class FakeObsReqClient:
    def __init__(self, **_kwargs) -> None:
        self.vcam_active = False
        self.current_scene = "Contenu"
        self.disconnected = False
        self.scenes = [{"sceneName": "Contenu"}, {"sceneName": "Webcam"}, {"sceneName": "Slides"}]

    def get_scene_list(self):
        return SimpleNamespace(
            current_program_scene_name=self.current_scene,
            scenes=self.scenes,
        )

    def get_virtual_cam_status(self):
        return SimpleNamespace(output_active=self.vcam_active)

    def start_virtual_cam(self) -> None:
        self.vcam_active = True

    def set_current_program_scene(self, name: str) -> None:
        if not any(s["sceneName"] == name for s in self.scenes):
            raise RuntimeError(f"Scène introuvable : {name}")
        self.current_scene = name

    def disconnect(self) -> None:
        self.disconnected = True


def test_obs_controller_starts_virtual_cam_and_toggles_scenes() -> None:
    fake = FakeObsReqClient()
    cfg = AppConfig()
    cfg.general.mode = "obs"
    cfg.obs.scene_content = "Contenu"
    cfg.obs.scene_webcam = "Webcam"
    cfg.obs.auto_start_virtual_cam = True

    ctrl = ObsModeController(cfg, client_factory=lambda **kw: fake)
    ctrl.start(initial_slot="content")
    assert fake.vcam_active is True
    assert fake.current_scene == "Contenu"

    st1 = ctrl.toggle()
    assert fake.current_scene == "Webcam"
    assert st1["active_slot"] == "real"

    st2 = ctrl.toggle()
    assert fake.current_scene == "Contenu"
    assert st2["active_slot"] == "content"

    st3 = ctrl.switch("content", target="Slides")
    assert fake.current_scene == "Slides"
    assert st3["active_source"]["name"] == "Slides"

    ctrl.stop()
    assert fake.disconnected is True
