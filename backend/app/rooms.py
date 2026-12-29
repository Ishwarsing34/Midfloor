"""LiveKit rooms, access tokens and agent dispatch."""
import datetime
import json
import logging

from livekit import api

from .config import settings

log = logging.getLogger("midfloor.rooms")
AGENT_NAME = "asha"


class Rooms:
    def __init__(self) -> None:
        self._api: api.LiveKitAPI | None = None

    @property
    def lk(self) -> api.LiveKitAPI:
        if not self._api:
            self._api = api.LiveKitAPI(settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret)
        return self._api

    async def aclose(self) -> None:
        if self._api:
            await self._api.aclose()

    async def open(self, room: str, call_id: str) -> None:
        await self.lk.room.create_room(api.CreateRoomRequest(name=room, empty_timeout=60, departure_timeout=20, max_participants=5))
        await self.call_agent(room, call_id)

    async def call_agent(self, room: str, call_id: str) -> None:
        await self.lk.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(agent_name=AGENT_NAME, room=room, metadata=json.dumps({"call_id": call_id}))
        )

    async def call_agent_again(self, room: str, call_id: str) -> None:
        """LiveKit asks for an agent once. If none was signed in at that moment, nobody would ever come."""
        try:
            asked = await self.lk.agent_dispatch.list_dispatch(room)
            if not any(d.state.jobs for d in asked):
                log.warning("no agent took %s, so asking again", room)
                await self.call_agent(room, call_id)
        except api.TwirpError as e:
            log.info("could not ask again for %s (%s)", room, e.code)

    async def close(self, room: str) -> None:
        try:
            await self.lk.room.delete_room(api.DeleteRoomRequest(room=room))
        except api.TwirpError as e:
            log.info("room %s was already closed (%s)", room, e.code)

    async def remove_agent(self, room: str) -> None:
        """Clear a dead agent out of the room so the page stops showing it."""
        try:
            people = await self.lk.room.list_participants(api.ListParticipantsRequest(room=room))
            for p in people.participants:
                if p.kind == api.ParticipantInfo.Kind.AGENT:
                    await self.lk.room.remove_participant(api.RoomParticipantIdentity(room=room, identity=p.identity))
        except api.TwirpError as e:
            log.info("no agent to remove from %s (%s)", room, e.code)

    def token(self, room: str, identity: str, name: str) -> str:
        return (
            api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
            .with_identity(identity).with_name(name)
            .with_ttl(datetime.timedelta(minutes=10))
            .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True, can_publish_data=False))
            .to_jwt()
        )

    def read_webhook(self, body: str, auth: str):
        verifier = api.TokenVerifier(settings.livekit_api_key, settings.livekit_api_secret)
        return api.WebhookReceiver(verifier).receive(body, auth)


rooms = Rooms()
