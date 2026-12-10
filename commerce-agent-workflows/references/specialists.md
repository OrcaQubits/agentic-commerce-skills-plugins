# Specialist skills

These plugins install separately. If one is missing, name it and continue with
what can be decided without it. Do not recreate its protocol details from memory.

| Need | Skills |
| --- | --- |
| Measure a site or integration | `commerce-readiness:readiness-audit` |
| Plan fixes from a report | `commerce-readiness:readiness-fix-plan` |
| UCP discovery, catalog, checkout | `ucp-agentic-commerce:ucp-setup`, `ucp-agentic-commerce:ucp-catalog`, `ucp-agentic-commerce:ucp-checkout-rest` |
| UCP account linking, orders | `ucp-agentic-commerce:ucp-identity-linking`, `ucp-agentic-commerce:ucp-orders-webhooks` |
| ACP checkout, feeds, payment | `acp-agentic-commerce:acp-checkout-rest`, `acp-agentic-commerce:acp-product-feed`, `acp-agentic-commerce:acp-delegated-payment` |
| Signed purchase authority | `ap2-agentic-payments:ap2-agent-authorization`, `ap2-agentic-payments:ap2-dispute-accountability` |
| Recognize an agent's requests | `trusted-agent-protocol:tap-merchant-verification` |
| Pay for an API or tool | `stripe-mpp:mpp-setup`, `x402-agentic-payments:x402-spend-policy` |
| Agent-to-agent tasks | `a2a-multi-agent:a2a-task-lifecycle` |
| Tools in a web page | `webmcp-browser-agents:webmcp-commerce-tools` |
| Product markup and questions | `nlweb-protocol:nlweb-schema-org-grounding` |

| Platform | Catalog | Orders or checkout |
| --- | --- | --- |
| Shopify | `shopify-commerce:shopify-catalog` | `shopify-commerce:shopify-agentic-ucp` |
| WooCommerce | `woocommerce-commerce:woo-catalog` | `woocommerce-commerce:woo-checkout` |
| Magento | `magento2-commerce:magento-catalog` | `magento2-commerce:magento-checkout` |
| BigCommerce | `bigcommerce-commerce:bc-catalog` | `bigcommerce-commerce:bc-checkout` |
| Salesforce | `salesforce-commerce:sf-catalog` | `salesforce-commerce:sf-orders` |
| Medusa | `medusa-commerce:medusa-catalog` | `medusa-commerce:medusa-cart-checkout` |
| Saleor | `saleor-commerce:saleor-catalog` | `saleor-commerce:saleor-checkout` |
| Spree | `spree-commerce:spree-catalog` | `spree-commerce:spree-checkout` |

## Hand off usefully

Give the specialist the decision it implements, the responsible role, the facts
with their sources, the approval and failure rules, and the cases that must
pass. Ask it to fetch current documentation and return what it tested.
