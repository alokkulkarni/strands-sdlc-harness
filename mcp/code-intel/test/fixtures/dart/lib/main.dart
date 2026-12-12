import 'orders.dart';

void main() {
  show(HttpOrderRepository());
}

void show(OrderRepository repo) {
  repo.fetch(1);
}
