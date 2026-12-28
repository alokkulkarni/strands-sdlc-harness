package com.example.accounts;

import static org.hamcrest.Matchers.hasItem;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

/** CHG-0001 REQ-ACC-010 (red: written by backend-qa before the implementation). */
@SpringBootTest
@AutoConfigureMockMvc
@ActiveProfiles("test")
class AccountNicknameTest {

  @Autowired private MockMvc mvc;

  private ResultActions setNickname(long id, String nickname) throws Exception {
    return mvc.perform(
        put("/api/accounts/{id}/nickname", id)
            .contentType(MediaType.APPLICATION_JSON)
            .content("{\"nickname\": \"" + nickname + "\"}"));
  }

  @Test
  void REQ_ACC_010_AC1_sets_the_nickname_and_get_returns_it() throws Exception {
    setNickname(1, "Holiday fund")
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.id").value(1))
        .andExpect(jsonPath("$.nickname").value("Holiday fund"));
    mvc.perform(get("/api/accounts/1"))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.nickname").value("Holiday fund"));
  }

  @Test
  void REQ_ACC_010_AC2_trims_the_nickname() throws Exception {
    setNickname(3, "  Rainy day  ")
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.nickname").value("Rainy day"));
  }

  @Test
  void REQ_ACC_010_AC2_accepts_exactly_30_characters() throws Exception {
    setNickname(3, "a".repeat(30)).andExpect(status().isOk());
  }

  @Test
  void REQ_ACC_010_AC2_rejects_a_blank_nickname_and_keeps_the_stored_one() throws Exception {
    setNickname(4, "Before").andExpect(status().isOk());
    setNickname(4, "   ")
        .andExpect(status().isBadRequest())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
        .andExpect(jsonPath("$.errors[*].field", hasItem("nickname")));
    mvc.perform(get("/api/accounts/4")).andExpect(jsonPath("$.nickname").value("Before"));
  }

  @Test
  void REQ_ACC_010_AC2_rejects_more_than_30_characters() throws Exception {
    setNickname(4, "a".repeat(31))
        .andExpect(status().isBadRequest())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
        .andExpect(jsonPath("$.errors[*].field", hasItem("nickname")));
  }

  @Test
  void REQ_ACC_010_AC3_unknown_account_is_404_problem() throws Exception {
    setNickname(99, "Holiday fund")
        .andExpect(status().isNotFound())
        .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
        .andExpect(jsonPath("$.detail").value("account 99 not found"));
  }

  @Test
  void REQ_ACC_010_AC4_an_account_without_a_nickname_returns_null() throws Exception {
    mvc.perform(get("/api/accounts/2"))
        .andExpect(status().isOk())
        .andExpect(content().string(org.hamcrest.Matchers.containsString("\"nickname\":null")));
  }
}
