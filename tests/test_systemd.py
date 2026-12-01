from gemflow import systemd


def test_units_render(tmp_path):
    svc, timer = systemd.render("/home/<user>/.local/bin/gemflow")
    assert "ExecStart=/home/<user>/.local/bin/gemflow updater run" in svc
    assert "OnCalendar=*:0/30" in timer and "Persistent=true" in timer


def test_install_writes_and_enables(tmp_path):
    calls = []
    systemd.install("/x/gemflow", unit_dir=tmp_path, run=lambda argv: calls.append(argv) or 0)
    assert (tmp_path / "gemflow-gflow-update.timer").is_file()
    assert ["systemctl", "--user", "enable", "--now", "gemflow-gflow-update.timer"] in calls
