import 'package:http/http.dart' as http;

abstract class OrderRepository {
  Future<String> fetch(int id);
}

class HttpOrderRepository implements OrderRepository {
  @override
  Future<String> fetch(int id) async {
    final response = await http.get(Uri.parse('https://api.example.com/orders/$id'));
    return response.body;
  }
}
