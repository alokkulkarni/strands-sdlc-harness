package characterisation;

import static org.junit.jupiter.api.Assertions.assertEquals;

import io.cucumber.java.Before;
import io.cucumber.java.Scenario;
import io.cucumber.java.en.Given;
import io.cucumber.java.en.Then;
import io.cucumber.java.en.When;
import java.math.BigDecimal;
import java.util.List;

/** Step definitions behind the adapter: one account in, its interest record out. */
public class InterestSteps {
  private String caseId;
  private AccountRecord account;
  private InterestRecord result;

  @Before
  public void name(Scenario scenario) {
    String uri = scenario.getUri().toString();
    String feature = uri.substring(uri.lastIndexOf('/') + 1).replace(".feature", "");
    caseId = "scenario-" + feature + "-L" + scenario.getLine();
  }

  @Given("an account {string} of type {string} with balance {bigdecimal}, rate {int} basis points and {int} days")
  public void anAccount(String id, String type, BigDecimal balance, int rate, int days) {
    account = new AccountRecord(id, type, balance, rate, days);
  }

  @When("the interest batch runs")
  public void theBatchRuns() throws Exception {
    List<InterestRecord> out = Characterisation.runBatch(List.of(account));
    Characterisation.record(caseId, out);
    assertEquals(1, out.size(), "one output record per account");
    result = out.get(0);
  }

  @Then("the interest is {bigdecimal}")
  public void interest(BigDecimal v) {
    assertEquals(v, result.interest());
  }

  @Then("the tax is {bigdecimal}")
  public void tax(BigDecimal v) {
    assertEquals(v, result.tax());
  }

  @Then("the fee is {bigdecimal}")
  public void fee(BigDecimal v) {
    assertEquals(v, result.fee());
  }

  @Then("the new balance is {bigdecimal}")
  public void newBalance(BigDecimal v) {
    assertEquals(v, result.newBalance());
  }

  @Then("the status is {string}")
  public void status(String v) {
    assertEquals(v, result.status());
  }
}
