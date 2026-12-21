"""api-core FastAPI application entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from shared.logging import TraceIDMiddleware, configure_logging

from .routers import auth, health, internal, invitations, teams, users


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    yield


app = FastAPI(title="code-shepherd api-core", version="0.1.0", lifespan=lifespan)

app.add_middleware(TraceIDMiddleware)

app.include_router(health.router, tags=["health"])
app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(users.router, prefix="/users", tags=["users"])
app.include_router(teams.router, prefix="/teams", tags=["teams"])
app.include_router(invitations.router, prefix="/invitations", tags=["invitations"])
app.include_router(internal.router, prefix="/internal", tags=["internal"])
