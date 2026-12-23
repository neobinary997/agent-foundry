package com.agentfoundry.channel.feishu;

import com.agentfoundry.channel.ChannelAdapter;
import com.agentfoundry.channel.ChannelConnection;
import com.agentfoundry.channel.ChannelCredentials;
import okhttp3.OkHttpClient;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

@Component
public final class FeishuChannelAdapter implements ChannelAdapter {
    private final OkHttpClient client;
    private final ObjectMapper json;

    public FeishuChannelAdapter(OkHttpClient client, ObjectMapper json) {
        this.client = client;
        this.json = json;
    }

    @Override
    public String type() {
        return "FEISHU";
    }

    @Override
    public ChannelConnection open(ChannelCredentials credentials) {
        return new FeishuChannelConnection(credentials, new FeishuHttpApi(client, json, credentials), json);
    }
}
