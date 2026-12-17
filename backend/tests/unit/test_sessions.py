import pytest

from app.database.session import get_db_session


class FakeSession:
    def __init__(self) -> None:
        self.committed = False
        self.rolled_back = False

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True

    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False


class FakeFactory:
    def __init__(self) -> None:
        self.session = FakeSession()

    def __call__(self) -> FakeSession:
        return self.session


@pytest.mark.asyncio
async def test_session_commits_when_the_unit_of_work_finishes() -> None:
    factory = FakeFactory()
    generator = get_db_session(factory)  # type: ignore[arg-type]
    session = await anext(generator)
    assert session is factory.session
    with pytest.raises(StopAsyncIteration):
        await anext(generator)
    assert factory.session.committed
    assert not factory.session.rolled_back


@pytest.mark.asyncio
async def test_session_rolls_back_when_the_unit_of_work_fails() -> None:
    factory = FakeFactory()
    generator = get_db_session(factory)  # type: ignore[arg-type]
    await anext(generator)
    with pytest.raises(RuntimeError):
        await generator.athrow(RuntimeError("boom"))
    assert factory.session.rolled_back
    assert not factory.session.committed
