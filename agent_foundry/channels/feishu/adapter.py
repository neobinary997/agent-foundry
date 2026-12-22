from agent_foundry.channels.adapters import ChannelType, ConfigField

FEISHU = ChannelType(
    "feishu",
    ("websocket",),
    (
        ConfigField("application_id", "App ID"),
        ConfigField("app_secret", "App Secret", sensitive=True),
    ),
)
