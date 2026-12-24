from minime.cli.main import RECOVERABLE_SCHEDULER_STAGES


def test_watchdog_recovery_includes_running_tests_but_not_document_close():
    assert "running_tests" in RECOVERABLE_SCHEDULER_STAGES
    assert "implementing" in RECOVERABLE_SCHEDULER_STAGES
    assert "doc_closing" not in RECOVERABLE_SCHEDULER_STAGES
