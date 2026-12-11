package com.example.legacy;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

/** The API's behaviour, which the upgrade must keep: these tests pass before and after it. */
@SpringBootTest
@AutoConfigureMockMvc
class AccountControllerTest {
  @Autowired private MockMvc mvc;

  @Test
  void createsAndReadsAnAccount() throws Exception {
    mvc.perform(
            post("/accounts")
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"owner\":\"Ada\",\"balance\":\"10.50\"}"))
        .andExpect(status().isCreated())
        .andExpect(jsonPath("$.id").isNumber())
        .andExpect(jsonPath("$.balance").value(10.50));
    mvc.perform(get("/accounts")).andExpect(status().isOk()).andExpect(jsonPath("$[0].owner").value("Ada"));
  }

  @Test
  void rejectsAnInvalidAccountWithTheErrorContract() throws Exception {
    mvc.perform(
            post("/accounts").contentType(MediaType.APPLICATION_JSON).content("{\"owner\":\"\",\"balance\":\"-1\"}"))
        .andExpect(status().isBadRequest())
        .andExpect(jsonPath("$.status").value(400))
        .andExpect(jsonPath("$.error").value("Bad Request"))
        .andExpect(jsonPath("$.fields").value(2));
  }

  @Test
  void answersNotFoundForAMissingAccount() throws Exception {
    mvc.perform(get("/accounts/999")).andExpect(status().isNotFound());
  }

  @Test
  void keepsTheTrailingSlash() throws Exception {
    // Spring Boot 3 stopped matching a trailing slash by default: clients that call /accounts/ must keep working
    mvc.perform(get("/accounts/")).andExpect(status().isOk());
  }
}
