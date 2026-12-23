package com.agentfoundry.common.exception;

import org.springframework.http.HttpStatus;

public enum ErrorCode {
    BAD_REQUEST(HttpStatus.BAD_REQUEST),
    CURRENT_PASSWORD_INVALID(HttpStatus.BAD_REQUEST),
    UNAUTHENTICATED(HttpStatus.UNAUTHORIZED),
    ALREADY_AUTHENTICATED(HttpStatus.CONFLICT),
    USERNAME_EXISTS(HttpStatus.CONFLICT),
    SELF_DISABLE_FORBIDDEN(HttpStatus.CONFLICT),
    LAST_SUPER_ADMIN(HttpStatus.CONFLICT),
    NOT_FOUND(HttpStatus.NOT_FOUND),
    CONFLICT(HttpStatus.CONFLICT),
    CONFIGURATION_ERROR(HttpStatus.UNPROCESSABLE_CONTENT),
    UPSTREAM_ERROR(HttpStatus.BAD_GATEWAY),
    INTERNAL_ERROR(HttpStatus.INTERNAL_SERVER_ERROR);

    private final HttpStatus httpStatus;

    ErrorCode(HttpStatus httpStatus) {
        this.httpStatus = httpStatus;
    }

    public HttpStatus httpStatus() {
        return httpStatus;
    }
}
