namespace Billing.Data;

public class Notifier
{
    private const string Queue = "billing-events";

    public void Start(ServiceBusClient client)
    {
        var sender = client.CreateSender(Queue);
        var processor = client.CreateProcessor("invoices", "billing");
        var receiver = client.CreateReceiver("refunds", new ServiceBusReceiverOptions());
        var other = client.CreateSender(Names.Other);
    }
}
