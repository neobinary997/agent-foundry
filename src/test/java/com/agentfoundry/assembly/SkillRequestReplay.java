package com.agentfoundry.assembly;

import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.runtime.AgentRuntime;
import com.agentfoundry.runtime.api.*;
import com.agentfoundry.skill.SkillDirectory;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;

/** Capture only the two skill results from prepared requests, before any business queries. */
public final class SkillRequestReplay {
    public static List<LlmMessage> capture(SkillDirectory directory, SkillDirectory.Summary skill, String path) {
        var agent = mock(AgentRuntimeSpec.class);
        when(agent.id()).thenReturn(7L);
        when(agent.skills()).thenReturn(List.of(skill));
        String question = "/" + skill.name() + " 排查";
        var context = new SkillContext(directory, agent, question, new ObjectMapper());
        var results = new ArrayList<LlmMessage>();
        var runtime = new AgentRuntime((request, stream, token) -> {
            var message = request.messages().getLast();
            results.add(message);
            if (results.size() == 1) {
                var read = new ToolCall("r", "read_skill_resource",
                        "{\"skill\":\"" + skill.name() + "\",\"path\":\"" + path + "\"}");
                return new LlmResponse("", "", List.of(read), "tool_calls", null);
            }
            return new LlmResponse("ok", "", List.of(), "stop", null);
        });
        var run = new RunContext(context.prompt(), List.of(), question, context.tools(), RunOptions.DEFAULT);
        assertThat(runtime.execute(run, ignored -> {}, null).status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(results).extracting(LlmMessage::toolName).containsExactly("load_skill", "read_skill_resource");
        return results;
    }
}
