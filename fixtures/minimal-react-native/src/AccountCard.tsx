import { Text, View } from "react-native";
import { formatMoney } from "./money";

export interface Account {
  id: number;
  owner: string;
  balance: string;
  currency: string;
}

export function AccountCard({ account }: { account: Account }) {
  return (
    <View accessibilityRole="summary">
      <Text accessibilityRole="header">{account.owner}</Text>
      <Text>{formatMoney(account.balance, account.currency)}</Text>
    </View>
  );
}
