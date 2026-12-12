using Accounts;
using Xunit;

namespace Accounts.Tests;

public class MoneyTests
{
    [Fact]
    public void REQ_ACC_001_AC1_formats_two_decimals()
    {
        Assert.Equal("GBP 1,250.50", Money.Format(1250.5m, "GBP"));
    }

    [Fact]
    public void REQ_ACC_001_AC2_rounds_half_away_from_zero()
    {
        Assert.Equal("GBP 0.13", Money.Format(0.125m, "GBP"));
    }
}
