package cn.javastack.springboot.payment.common;

import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(BizException.class)
    public ResponseEntity<ErrorDTO> biz(BizException e) {
        return ResponseEntity.status(e.getStatus()).body(new ErrorDTO(e.getCode(), e.getMessage()));
    }

    @ExceptionHandler({MethodArgumentNotValidException.class, HttpMessageNotReadableException.class, MissingRequestHeaderException.class})
    public ResponseEntity<ErrorDTO> badRequest(Exception e) {
        return ResponseEntity.badRequest().body(new ErrorDTO("BAD_REQUEST", e.getMessage()));
    }

}
