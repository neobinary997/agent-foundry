package com.agentfoundry.common.exception;

import com.agentfoundry.common.api.ApiResponse;
import com.agentfoundry.common.api.RequestIdHolder;
import jakarta.validation.ConstraintViolationException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.validation.FieldError;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingServletRequestParameterException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.servlet.resource.NoResourceFoundException;

import java.util.stream.Collectors;

@RestControllerAdvice
public class GlobalExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);

    @ExceptionHandler(BizException.class)
    public ResponseEntity<ApiResponse<Void>> handleBizException(BizException ex) {
        return error(ex.errorCode(), ex.getMessage());
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<ApiResponse<Void>> handleValidationException(MethodArgumentNotValidException ex) {
        String message = ex.getBindingResult().getFieldErrors().stream()
                .map(this::formatFieldError)
                .collect(Collectors.joining("; "));
        if (message.isBlank()) {
            message = "请求参数校验失败";
        }
        return error(ErrorCode.BAD_REQUEST, message);
    }

    @ExceptionHandler({
            ConstraintViolationException.class,
            HttpMessageNotReadableException.class,
            MissingServletRequestParameterException.class,
            MethodArgumentTypeMismatchException.class
    })
    public ResponseEntity<ApiResponse<Void>> handleBadRequest(Exception ex) {
        String message = switch (ex) {
            case HttpMessageNotReadableException ignored -> "请求体 JSON 格式不正确";
            case MethodArgumentTypeMismatchException mismatch -> mismatch.getName() + " 格式无效";
            case MissingServletRequestParameterException missing -> "缺少参数 " + missing.getParameterName();
            default -> "请求参数校验失败";
        };
        return error(ErrorCode.BAD_REQUEST, message);
    }

    @ExceptionHandler(org.springframework.web.multipart.MultipartException.class)
    public ResponseEntity<ApiResponse<Void>> handleUpload() {
        return error(ErrorCode.BAD_REQUEST, "请检查上传请求，单个文件不能超过 10 MB");
    }

    @ExceptionHandler(DataIntegrityViolationException.class)
    public ResponseEntity<ApiResponse<Void>> handleDataIntegrity(DataIntegrityViolationException ex) {
        log.warn("Data integrity violation: requestId={}, type={}", RequestIdHolder.current(),
                ex.getMostSpecificCause().getClass().getName());
        return error(ErrorCode.CONFLICT, "数据冲突：名称或唯一标识已存在");
    }

    @ExceptionHandler(NoResourceFoundException.class)
    public ResponseEntity<ApiResponse<Void>> handleMissingResource() {
        return error(ErrorCode.NOT_FOUND, "资源不存在");
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<ApiResponse<Void>> handleUnexpected(Exception ex) {
        log.error("Unhandled server exception: requestId={}, type={}", RequestIdHolder.current(), ex.getClass().getName());
        return error(ErrorCode.INTERNAL_ERROR, "服务器内部错误，请稍后重试");
    }

    private ResponseEntity<ApiResponse<Void>> error(ErrorCode code, String message) {
        // 建流前失败时，即使客户端只声明接收 SSE，也必须返回 JSON。
        return ResponseEntity.status(code.httpStatus()).contentType(MediaType.APPLICATION_JSON)
                .body(ApiResponse.error(code.name(), message));
    }

    private String formatFieldError(FieldError error) {
        return error.getField() + ": " + error.getDefaultMessage();
    }
}
