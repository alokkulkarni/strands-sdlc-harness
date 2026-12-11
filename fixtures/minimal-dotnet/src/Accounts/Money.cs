using System.Globalization;

namespace Accounts;

public static class Money
{
    /// <summary>Formats an amount for display, e.g. "GBP 1,250.50" (two decimals, away-from-zero rounding).</summary>
    public static string Format(decimal amount, string currency) =>
        string.Create(
            CultureInfo.InvariantCulture,
            $"{currency} {decimal.Round(amount, 2, MidpointRounding.AwayFromZero):N2}");
}
