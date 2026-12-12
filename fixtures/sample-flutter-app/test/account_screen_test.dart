import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sample_flutter_app/account.dart';
import 'package:sample_flutter_app/account_screen.dart';

class FakeRepository implements AccountRepository {
  FakeRepository(this.result);
  final Future<Account> Function() result;

  @override
  Future<Account> fetch(int id) => result();
}

void main() {
  testWidgets('REQ-ACC-003 AC-1 shows the owner and balance', (tester) async {
    final repo = FakeRepository(
      () async => const Account(id: 1, owner: 'Ada Lovelace', balance: '1250.50', currency: 'GBP'),
    );
    await tester.pumpWidget(MaterialApp(home: AccountScreen(repository: repo, accountId: 1)));
    await tester.pumpAndSettle();
    expect(find.text('Ada Lovelace'), findsOneWidget);
    expect(find.text('Balance: GBP 1250.50'), findsOneWidget);
  });

  testWidgets('REQ-ACC-003 AC-2 says when the account cannot be loaded', (tester) async {
    final repo = FakeRepository(() async => throw Exception('offline'));
    await tester.pumpWidget(MaterialApp(home: AccountScreen(repository: repo, accountId: 9)));
    await tester.pumpAndSettle();
    expect(find.text('We could not load this account.'), findsOneWidget);
  });
}
