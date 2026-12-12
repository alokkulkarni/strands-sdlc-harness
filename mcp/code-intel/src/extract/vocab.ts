// The rest of SDD 05 §4's vocabulary, as the walker sees it (RE-3): messaging destinations (Topic, Queue), ORM
// mappings (tables from JPA and EF Core), test cases (Test). Each pattern is a fixed name or annotation; destination
// and table names come only from a string literal or a constant of the same file, never guessed (ADR-0008).
import type { Node } from "web-tree-sitter";
import type { Confidence, Lang } from "../types.js";
import type { Annotation, AnnValue, Spec } from "./spec.js";
import { literalString } from "./spec.js";

/** A destination found, its name still to resolve against the file's constants (after the walk). */
export interface Channel {
  op: "PUBLISHES" | "CONSUMES";
  channel: "Topic" | "Queue";
  broker: string;
  /** One destination per value; an empty list is one unresolved destination. */
  values: AnnValue[];
  confidence: Confidence;
  binding?: true;
  exchange?: true;
  /** A name that must also resolve (a Service Bus subscription, a RabbitMQ routing key) for the reading to stand;
   * otherwise the destination is unresolved (counted). */
  requires?: AnnValue;
}

/** Test annotations and attributes, with the framework they belong to. */
const TEST_ANNOTATIONS: Record<string, string> = {
  Test: "junit",
  ParameterizedTest: "junit",
  RepeatedTest: "junit",
  TestFactory: "junit",
  TestTemplate: "junit",
};
const TEST_ATTRIBUTES: Record<string, string> = {
  Fact: "xunit",
  Theory: "xunit",
  Test: "nunit",
  TestCase: "nunit",
  TestCaseSource: "nunit",
  TestMethod: "mstest",
  DataTestMethod: "mstest",
};

/** The framework of a test method from its annotations (Java, Kotlin) or attributes (C#), else undefined. */
export function testFramework(lang: Lang, anns: Annotation[]): string | undefined {
  const table =
    lang === "csharp"
      ? TEST_ATTRIBUTES
      : lang === "java" || lang === "kotlin"
        ? TEST_ANNOTATIONS
        : undefined;
  if (!table) return undefined;
  for (const a of anns) if (Object.hasOwn(table, a.name)) return table[a.name];
  return undefined;
}

/** Test files by path: JS/TS and Dart test calls (`it`, `test`, `testWidgets`) count only in them. */
export const TEST_PATH = /(^|\/)(e2e|__tests__|tests?)\/|\.(test|spec)\.[cm]?[jt]sx?$|_test\.dart$/;

/** The test-case calls of a language, by callee name (no receiver). */
export function testCall(lang: Lang, name: string): boolean {
  if (lang === "dart") return name === "test" || name === "testWidgets";
  if (lang === "typescript" || lang === "tsx" || lang === "javascript")
    return name === "it" || name === "test";
  return false;
}

const vals = (a: Annotation, ...keys: string[]): AnnValue[] | undefined => {
  for (const k of keys) {
    const v = a.values?.[k];
    if (v?.length) return v;
  }
  return undefined;
};

/** Listener annotations (Spring Kafka, JMS, RabbitMQ, Cloud Stream) on a method or class. */
export function listenerChannels(anns: Annotation[]): Channel[] {
  const out: Channel[] = [];
  for (const a of anns) {
    const c = (
      channel: Channel["channel"],
      broker: string,
      values: AnnValue[] | undefined,
      extra: Partial<Channel> = {},
    ): void => {
      out.push({
        op: "CONSUMES",
        channel,
        broker,
        values: values ?? [],
        confidence: "high",
        ...extra,
      });
    };
    if (a.name === "KafkaListener") c("Topic", "kafka", vals(a, "topics"));
    else if (a.name === "JmsListener") c("Queue", "jms", vals(a, "destination"));
    else if (a.name === "RabbitListener") c("Queue", "rabbitmq", vals(a, "queues"));
    else if (a.name === "StreamListener")
      c("Topic", "spring-cloud-stream", vals(a, "", "value", "target"), {
        binding: true,
        confidence: "medium",
      });
  }
  return out;
}

const REF_TYPES = new Set([
  "identifier",
  "simple_identifier",
  "field_access",
  "member_expression",
  "member_access_expression",
  "navigation_expression",
  "scoped_identifier",
]);
/** Call arguments without wrappers (Kotlin `value_argument`, C# `argument`) and comments. */
export function argList(args: Node | null | undefined, spec: Spec): Node[] {
  if (!args) return [];
  return args.namedChildren
    .filter((c) => !spec.comments.has(c.type))
    .map((c) =>
      c.type === "value_argument" || c.type === "argument"
        ? (c.namedChildren.find(
            (k) => k.type !== "value_argument_label" && k.type !== "name_colon",
          ) ?? c)
        : c,
    );
}

/** An argument as an AnnValue: a literal, a (qualified) name, else an expression. */
export function argValue(n: Node | undefined, spec: Spec): AnnValue {
  if (!n) return { expr: true };
  const s = literalString(n, spec);
  if (s !== undefined) return { s };
  return REF_TYPES.has(n.type) && n.endIndex - n.startIndex <= 200
    ? { ref: n.text }
    : { expr: true };
}

/** Lambdas and method references: a RabbitTemplate MessagePostProcessor argument (Java, Kotlin). */
const CALLBACKS = new Set([
  "lambda_expression",
  "method_reference",
  "lambda_literal",
  "callable_reference",
]);
/** `CorrelationData` / `new CorrelationData(…)` as an argument; the text is read only of a short node (linear). */
export function isCorrelationData(n: Node): boolean {
  return n.endIndex - n.startIndex <= 200 && /^(new\s+)?CorrelationData\b/.test(n.text);
}
const KAFKA = new Set(["KafkaTemplate", "ReactiveKafkaProducerTemplate"]);
const JMS = new Set(["JmsTemplate", "JmsMessagingTemplate"]);
const RABBIT = new Set(["RabbitTemplate", "AmqpTemplate", "RabbitMessagingTemplate"]);
const CHANNEL_RECEIVER = /(^|\.)(ch|channel|\w*Channel)$/;

/** The object literal pairs of a kafkajs call's first argument: `{ topic, messages }`. */
function pairs(n: Node | undefined): Map<string, Node> {
  const m = new Map<string, Node>();
  if (n?.type !== "object") return m;
  for (const p of n.namedChildren) {
    if (p.type === "shorthand_property_identifier") m.set(p.text, p);
    if (p.type !== "pair") continue;
    const k = p.childForFieldName("key");
    const v = p.childForFieldName("value");
    if (k && v) m.set(k.text.replace(/^["']|["']$/g, ""), v);
  }
  return m;
}

/**
 * Publishing and consuming calls: Spring's KafkaTemplate, JmsTemplate, RabbitTemplate (by the receiver's declared
 * type) and StreamBridge; Azure Service Bus senders, receivers and processors; kafkajs producers and consumers (by the
 * call's object shape) and amqplib channels.
 */
export function callChannels(
  spec: Spec,
  name: string,
  receiver: string | undefined,
  receiverType: string | undefined,
  args: Node | null | undefined,
): Channel[] {
  const a = argList(args, spec);
  const v = (i: number): AnnValue => argValue(a[i], spec);
  const one = (
    op: Channel["op"],
    channel: Channel["channel"],
    broker: string,
    values: AnnValue[],
    confidence: Confidence,
    extra: Partial<Channel> = {},
  ): Channel[] => [{ op, channel, broker, values, confidence, ...extra }];
  const lang = spec.lang;
  if (lang === "java" || lang === "kotlin") {
    const t = receiverType ?? "";
    if (KAFKA.has(t) && name === "send")
      // send(ProducerRecord) and send(Message) carry the topic inside: not read, counted
      return one("PUBLISHES", "Topic", "kafka", a.length >= 2 ? [v(0)] : [], "high");
    if (KAFKA.has(t) && name === "sendDefault")
      return one("PUBLISHES", "Topic", "kafka", [], "high");
    if (JMS.has(t) && (name === "convertAndSend" || name === "send"))
      return one("PUBLISHES", "Queue", "jms", a.length >= 2 ? [v(0)] : [], "high");
    if (RABBIT.has(t) && (name === "convertAndSend" || name === "send")) {
      const third = a[2];
      // (routingKey, message, postProcessor | correlationData): the default exchange, the routing key a queue.
      if (a.length === 3 && third && (CALLBACKS.has(third.type) || isCorrelationData(third)))
        return one("PUBLISHES", "Queue", "rabbitmq", [v(0)], "high");
      if (a.length >= 3) {
        const ex = v(0);
        // The default exchange ("") routes by queue name: the routing key is the queue.
        if ("s" in ex && ex.s === "") return one("PUBLISHES", "Queue", "rabbitmq", [v(1)], "high");
        // (exchange, routingKey, message[, …]); with three arguments only when the routing key is a name we read.
        return a.length === 3
          ? one("PUBLISHES", "Topic", "rabbitmq", [ex], "medium", {
              exchange: true,
              requires: v(1),
            })
          : one("PUBLISHES", "Topic", "rabbitmq", [ex], "high", { exchange: true });
      }
      return one("PUBLISHES", "Queue", "rabbitmq", a.length === 2 ? [v(0)] : [], "high");
    }
    if (t === "StreamBridge" && name === "send" && a.length >= 2)
      return one("PUBLISHES", "Topic", "spring-cloud-stream", [v(0)], "medium", { binding: true });
    return [];
  }
  if (lang === "csharp") {
    // A ServiceBusClient by its declared type (a field, a parameter, a typed local), like Spring's templates.
    if (receiverType !== "ServiceBusClient") return [];
    if (name !== "CreateSender" && name !== "CreateReceiver" && name !== "CreateProcessor")
      return [];
    if (!a.length) return [];
    const op = name === "CreateSender" ? "PUBLISHES" : "CONSUMES";
    const second = a[1];
    // (queue) or (queue, new …Options()) name a queue; (topic, subscription) a topic when the subscription is a name
    // we read; any other second argument (an options variable) leaves the destination unresolved.
    if (
      !second ||
      second.type === "object_creation_expression" ||
      second.type === "implicit_object_creation_expression"
    )
      return one(op, "Queue", "azure-service-bus", [v(0)], "medium");
    return one(op, "Topic", "azure-service-bus", [v(0)], "medium", { requires: v(1) });
  }
  if (lang === "typescript" || lang === "tsx" || lang === "javascript") {
    const obj = pairs(a[0]);
    if (name === "send" && obj.has("topic") && obj.has("messages"))
      return one("PUBLISHES", "Topic", "kafka", [argValue(obj.get("topic"), spec)], "medium");
    if (name === "subscribe" && (obj.has("topic") || obj.has("topics"))) {
      const t = obj.get("topics");
      const values =
        t?.type === "array"
          ? t.namedChildren.map((n) => argValue(n, spec))
          : [argValue(obj.get("topic") ?? t, spec)];
      return one("CONSUMES", "Topic", "kafka", values, "medium");
    }
    if (name === "sendToQueue" && a.length >= 2)
      return one("PUBLISHES", "Queue", "amqp", [v(0)], "medium");
    if (receiver && CHANNEL_RECEIVER.test(receiver)) {
      if (name === "consume" && a.length >= 2)
        return one("CONSUMES", "Queue", "amqp", [v(0)], "medium");
      if (name === "publish" && a.length >= 3) {
        const ex = v(0);
        // The default exchange ("") routes by queue name.
        if ("s" in ex && ex.s === "") return one("PUBLISHES", "Queue", "amqp", [v(1)], "medium");
        return one("PUBLISHES", "Topic", "amqp", [ex], "medium", { exchange: true });
      }
    }
  }
  return [];
}

const REPOSITORY =
  /^(?:[\w.]+\.)?(?:JpaRepository|CrudRepository|PagingAndSortingRepository|ListCrudRepository|ListPagingAndSortingRepository|ReactiveCrudRepository|CoroutineCrudRepository)\s*<\s*([\w.]+)/;

/** The entity a Spring Data repository manages, from a supertype as written (`JpaRepository<Account, Long>`). */
export function repositoryEntity(supertype: string): string | undefined {
  const m = REPOSITORY.exec(supertype.slice(0, 300));
  return m ? m[1]?.split(".").pop() : undefined;
}

/** `modelBuilder.Entity<Order>()` in a receiver: the entity a `ToTable` call maps. */
export function efEntityOf(receiver: string | undefined): string | undefined {
  const m = /\bEntity\s*<\s*([\w.]+)\s*>\s*\(\s*\)/.exec(receiver ?? "");
  return m ? m[1]?.split(".").pop() : undefined;
}

/** A token use in UI code: `var(--brand)`. */
export const VAR_USE = /var\(\s*(--[A-Za-z0-9_-]{1,80})/g;
/** A token definition, as ui.ts reads design tokens: `--brand: #0a5;` at the start of a line. */
export const TOKEN_DEF = /^\s*(--[A-Za-z0-9_-]{1,80})\s*:\s*([^;{}]{1,200});/;

/**
 * A name from a literal or a constant of the same file: a bare constant (one value in the file), or `Class.NAME`
 * declared by that class of this file. Placeholders (`${…}`, `#{…}`), empty names and expressions do not resolve.
 */
export function resolveName(
  v: AnnValue,
  consts: ReadonlyMap<string, string | null>,
  qualified: ReadonlyMap<string, string | null>,
): string | undefined {
  let s: string | undefined | null;
  if ("s" in v) s = v.s;
  else if ("ref" in v) {
    const parts = v.ref.replace(/\s+/g, "").split(".");
    const last = parts.pop() ?? "";
    const qualifier = parts[parts.length - 1];
    s = qualifier === undefined ? consts.get(last) : qualified.get(`${qualifier}.${last}`);
  }
  if (!s || s.length > 200 || /\$\{|#\{/.test(s)) return undefined;
  return s;
}
