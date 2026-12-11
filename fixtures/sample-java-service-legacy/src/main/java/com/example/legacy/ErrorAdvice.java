package com.example.legacy;

import java.util.LinkedHashMap;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/** Validation errors as {status, error, fields}: the error contract clients rely on. */
@RestControllerAdvice
public class ErrorAdvice {
  @ExceptionHandler(MethodArgumentNotValidException.class)
  public ResponseEntity<Map<String, Object>> invalid(MethodArgumentNotValidException e) {
    ResponseEntity<Map<String, Object>> base = ResponseEntity.badRequest().build();
    Map<String, Object> body = new LinkedHashMap<String, Object>();
    body.put("status", base.getStatusCodeValue());
    body.put("error", base.getStatusCode().getReasonPhrase());
    body.put("fields", e.getBindingResult().getFieldErrorCount());
    return new ResponseEntity<Map<String, Object>>(body, HttpStatus.BAD_REQUEST);
  }
}
