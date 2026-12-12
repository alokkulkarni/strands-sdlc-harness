package com.example.accounts;

import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

/** 404 as application/problem+json (RFC 9457), through Spring's ProblemDetail support. */
public class AccountNotFoundException extends ResponseStatusException {

  private static final long serialVersionUID = 1L;

  public AccountNotFoundException(long id) {
    super(HttpStatus.NOT_FOUND, "account " + id + " not found");
  }
}
