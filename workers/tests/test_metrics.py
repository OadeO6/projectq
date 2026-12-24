import urllib.request

from projectq_workers.metrics import serve


def test_a_worker_answers_metrics() -> None:
    at = serve("127.0.0.1:0", "1262c40")
    assert at.startswith("127.0.0.1:")  # not on every interface
    with urllib.request.urlopen(f"http://{at}/metrics") as answer:
        body = answer.read().decode()
    build, python = 'build_info{build="1262c40"} 1.0', "python_info{"
    for want in (build, python, "process_resident_memory_bytes", "task_duration_seconds"):
        assert want in body
