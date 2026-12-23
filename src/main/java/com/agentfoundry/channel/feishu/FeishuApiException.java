package com.agentfoundry.channel.feishu;

final class FeishuApiException extends IllegalStateException {
    private final int code;
    private final boolean uncertain;

    FeishuApiException(int code, boolean uncertain) {
        super("飞书接口调用失败");
        this.code = code;
        this.uncertain = uncertain;
    }

    int code() {
        return code;
    }

    boolean uncertain() {
        return uncertain;
    }
}
