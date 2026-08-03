# Webot EU WebSocket API Documentation

Real-time market data and account streams.

See [Webot EU Open API](./webot-openapi.md) for the REST API reference.

## General Information

| Item | Description |
|------|-------------|
| Public Stream | `wss://ws.webotexchange.com/wsPub` |
| Private Stream | `wss://ws.webotexchange.com/ws` |
| Protocol | WSS |
| Data Format | JSON |

Public and private streams use **different paths**. The private stream requires authentication via query parameters; the public stream does not.

### Limits

- Up to **10 connections** per IP address.
- Each connection has a maximum number of subscribed topics. Exceeding it returns `SUBSCRIBED_TOPICS_EXCEED_LIMIT`.

---

## Authentication

Only the private stream (`/ws`) requires authentication. Three query parameters must be sent:

| Parameter | Type | Description |
|-----------|------|-------------|
| key | string | Your API Key |
| timestamp | integer | Current time in milliseconds |
| signature | string | HMAC SHA256 hex signature |

### Signature Construction

1. Obtain current timestamp in milliseconds.
2. Set query parameters as key-value pairs: `key=value` (only `key` and `timestamp`).
3. Sort the key-value pairs in ascending ASCII order by key and join with `&`.
4. Append the result to the `PATH` (`/ws`) with `?` to build `PATH_URL`.
5. Append the literal string `websocket_auth` to the result.
6. Generate HMAC SHA256 using your API Secret and the result, then convert to hexadecimal.
7. Assign the hex result to `signature` and add it to the query string.

### Worked Example

Given the following API Key / Secret and timestamp:

```
key:       OElNn5D_Frnf5MR0ChjYdG7PunK0AOgHTvevwzWS
secret:    NFqv4MB3hB0SOiEsJNDP9e0jDdKPWbDqS_Z1dbU4
timestamp: 1655896754515
```

Step 3 — sorted and joined query string:

```
key=OElNn5D_Frnf5MR0ChjYdG7PunK0AOgHTvevwzWS&timestamp=1655896754515
```

Step 4 — `PATH_URL`:

```
/ws?key=OElNn5D_Frnf5MR0ChjYdG7PunK0AOgHTvevwzWS&timestamp=1655896754515
```

Step 5 — append `websocket_auth`:

```
/ws?key=OElNn5D_Frnf5MR0ChjYdG7PunK0AOgHTvevwzWS&timestamp=1655896754515websocket_auth
```

Step 6 — HMAC SHA256 hex result:

```
3e901247350e744353f4a7a479fd67181184a627b119352ec1b7a432925e772c
```

Step 7 — final connection URL:

```
wss://ws.webotexchange.com/ws?key=OElNn5D_Frnf5MR0ChjYdG7PunK0AOgHTvevwzWS&timestamp=1655896754515&signature=3e901247350e744353f4a7a479fd67181184a627b119352ec1b7a432925e772c
```

> `test_ws_openapi.py` asserts against this worked example in `test_signature()`, so you can use it to validate your own signing implementation.

---

## Message Format

### Request Fields

| Field | Description |
|-------|-------------|
| op | Operation: `SUBSCRIBE` or `UNSUBSCRIBE` |
| topic | Topic name: `TRADE`, `DEPTH`, `ORDER`, `FILL`, `BALANCE` |
| symbol | Trading pair, e.g. `BTC_USDC`. Not required for `BALANCE` |

### Response Fields

| Field | Description |
|-------|-------------|
| topic | Topic name |
| symbol | Trading pair |
| op | `PING` or `CLOSE` |
| type | Response of `SUBSCRIBE` / `UNSUBSCRIBE` |
| data | Subscribed message payload |
| timestamp | Time in milliseconds |
| code | Error code |
| message | Error message |

### Subscribe

Request:

```json
{"op": "SUBSCRIBE", "topic": "ORDER", "symbol": "BTC_USDC"}
```

Response:

```json
{"type": "SUBSCRIBED", "topic": "ORDER", "symbol": "BTC_USDC"}
```

### Unsubscribe

Request:

```json
{"op": "UNSUBSCRIBE", "topic": "ORDER", "symbol": "BTC_USDC"}
```

Response:

```json
{"type": "UNSUBSCRIBED", "topic": "ORDER", "symbol": "BTC_USDC"}
```

---

## Heartbeat

The server sends a `PING` message every 15 seconds:

```json
{"op": "PING", "timestamp": 1785728118041}
```

The client must reply with `PONG` after receiving `PING`. The `PONG` timestamp does not need to match the `PING` timestamp — send the latest timestamp:

```json
{"op": "PONG", "timestamp": 1785728118100}
```

If the server does not receive a `PONG` reply after sending 3 `PING` heartbeats, it closes the connection and sends:

```json
{"op": "CLOSE", "timestamp": 1785728118041}
```

---

## Error Codes

| Error Code | Description |
|------------|-------------|
| INVALID_OP | Invalid op |
| INVALID_TOPIC | Invalid topic |
| INVALID_SYMBOL | Invalid symbol |
| PARAMETER_ERROR | Parameter error |
| SUBSCRIBED_TOPICS_EXCEED_LIMIT | The number of subscribed topics on a single connection exceeds the limit |

Error messages arrive as regular frames:

```json
{"type": "ERROR", "code": "INVALID_SYMBOL", "message": "symbol error"}
```

---

## Public Stream

Connect to `wss://ws.webotexchange.com/wsPub`. No authentication required.

### TRADE

Provides data on all trades in the market. Up to 100 trades per message, sorted by timestamp in descending order.

**Subscribe:**

```json
{
  "op": "SUBSCRIBE",
  "topic": "TRADE",
  "symbol": "BTC_USDC"
}
```

**Data Fields:**

| Field | Type | Description |
|-------|------|-------------|
| symbol | string | Trading pair |
| tradeId | string | Trade ID |
| price | string | Price of the trade |
| size | string | Quantity of the trade |
| side | string | `BUY` or `SELL`, from the liquidity TAKER's perspective |
| timestamp | integer | Filled timestamp in milliseconds |

**Message Example:**

```json
{
  "topic": "TRADE",
  "symbol": "BTC_USDC",
  "data": [
    {
      "symbol": "BTC_USDC",
      "tradeId": "200000000000000441",
      "price": "65845.49",
      "size": "0.000026",
      "side": "SELL",
      "timestamp": 1785305470314
    },
    {
      "symbol": "BTC_USDC",
      "tradeId": "200000000000000440",
      "price": "66000.00",
      "size": "0.000104",
      "side": "SELL",
      "timestamp": 1785305470314
    }
  ],
  "timestamp": 1785728108557
}
```

---

### DEPTH

Provides the latest market-by-price order book.

**Subscribe:**

```json
{
  "op": "SUBSCRIBE",
  "topic": "DEPTH",
  "symbol": "BTC_USDC",
  "limit": 5
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| limit | integer | No | Number of price levels per side, range 1-100 |

**Data Fields:**

| Field | Type | Description |
|-------|------|-------------|
| bids | array | Bid list, each item is `[price, size]`, best price first |
| asks | array | Ask list, each item is `[price, size]`, best price first |

**Message Example:**

```json
{
  "topic": "DEPTH",
  "symbol": "BTC_USDC",
  "data": {
    "bids": [
      ["65845.49", "0.000024"],
      ["65800.00", "0.000079"],
      ["65665.23", "0.000050"],
      ["65600.00", "0.000104"],
      ["65484.97", "0.000050"]
    ],
    "asks": [
      ["66200.00", "0.000104"],
      ["66206.00", "0.000050"],
      ["66386.26", "0.000050"],
      ["66400.00", "0.000104"],
      ["66566.52", "0.000050"]
    ]
  },
  "timestamp": 1785728108557
}
```

---

## Private Stream

Connect to `wss://ws.webotexchange.com/ws` with `key`, `timestamp`, and `signature` query parameters. See [Authentication](#authentication).

### ORDER

Streams updates to your orders across all markets.

**Update speed:** once every 250ms when there are multiple changes; once every 5000ms when there is no change.

**Subscribe:**

```json
{
  "op": "SUBSCRIBE",
  "topic": "ORDER",
  "symbol": "BTC_USDC"
}
```

**Message Example:**

```json
{
  "topic": "ORDER",
  "symbol": "BTC_USDC",
  "data": {
    "orderId": 1234567890,
    "symbol": "BTC_USDC",
    "type": "LIMIT",
    "side": "BUY",
    "price": "65000.00",
    "size": "0.1000",
    "filledSize": "0.0500",
    "filledAmount": "3250.00",
    "fee": "0.15",
    "feeCoin": "USDC",
    "IOC": false,
    "status": "OPEN",
    "clientOrderId": "9e3d93d6-e9a4-465a-a39c-2e48568fe194",
    "createTime": 1785728051102,
    "updateTime": 1785728051102
  },
  "timestamp": 1785728108557
}
```

**Data Fields:** same as the REST [Order Response Fields](./webot-openapi.md#order-response-fields).

---

### FILL

Streams your fills across all markets.

**Subscribe:**

```json
{
  "op": "SUBSCRIBE",
  "topic": "FILL",
  "symbol": "BTC_USDC"
}
```

**Message Example:**

```json
{
  "topic": "FILL",
  "symbol": "BTC_USDC",
  "data": {
    "id": 9876543210,
    "orderId": 1234567890,
    "symbol": "BTC_USDC",
    "side": "BUY",
    "role": "TAKER",
    "price": "65000.00",
    "size": "0.1000",
    "fee": "0.15",
    "feeCoin": "USDC",
    "timestamp": 1785728051102
  },
  "timestamp": 1785728108557
}
```

**Data Fields:** same as the REST [Fill Response Fields](./webot-openapi.md#fill-response-fields).

---

### BALANCE

Streams your assets. No `symbol` parameter.

**Subscribe:**

```json
{
  "op": "SUBSCRIBE",
  "topic": "BALANCE"
}
```

**Message Example:**

```json
{
  "topic": "BALANCE",
  "data": {
    "balances": [
      {
        "coin": "BTC",
        "free": "0.90000000",
        "frozen": "0.00000000"
      },
      {
        "coin": "USDC",
        "free": "100.00000000",
        "frozen": "900.00000000"
      }
    ],
    "timestamp": 1785728051102
  },
  "timestamp": 1785728108557
}
```

**Data Fields:**

| Field | Type | Description |
|-------|------|-------------|
| coin | string | Cryptocurrency identifier, e.g. `BTC` |
| free | string | Available balance |
| frozen | string | Frozen balance |
