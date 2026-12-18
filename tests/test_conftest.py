from testcontainers.core.docker_client import get_docker_host


def test_test_containers_run_on_native_docker_engine() -> None:
    # Stack rule: never Docker Desktop, even when it is the current docker context.
    assert get_docker_host() == "unix:///var/run/docker.sock"
