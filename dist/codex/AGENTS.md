# Agentic Commerce — Agent Rules

This repository contains expert knowledge for agentic commerce protocols and platforms. Each plugin directory has its own AGENTS.md with detailed rules and skills.

## Plugins

| Plugin | Description |
|--------|-------------|
| [ucp-agentic-commerce](./ucp-agentic-commerce/AGENTS.md) | Universal Commerce Protocol (UCP) — Google/Shopify agentic commerce across REST, MCP, A2A, and Embedded bindings |
| [acp-agentic-commerce](./acp-agentic-commerce/AGENTS.md) | Agentic Commerce Protocol (ACP) — OpenAI/Stripe open standard for AI-agent-mediated commerce |
| [a2a-multi-agent](./a2a-multi-agent/AGENTS.md) | A2A (Agent-to-Agent) protocol — Google multi-agent communication with Agent Cards, tasks, and streaming |
| [ap2-agentic-payments](./ap2-agentic-payments/AGENTS.md) | AP2 (Agent Payments Protocol) — Google agentic payment mandates, VDCs, and cryptographic signing |
| [magento2-commerce](./magento2-commerce/AGENTS.md) | Magento 2 Open Source — module development, DI, plugins, EAV, APIs, checkout, catalog, and PHP 8.x |
| [webmcp-browser-agents](./webmcp-browser-agents/AGENTS.md) | WebMCP (Web Model Context Protocol) — browser-native API for agent-ready websites, structured tool registration, declarative forms, and human-in-the-loop commerce |
| [bigcommerce-commerce](./bigcommerce-commerce/AGENTS.md) | BigCommerce — Stencil themes, REST/GraphQL APIs, single-click apps, checkout SDK, headless with Catalyst/Next.js, and Node.js patterns |
| [shopify-commerce](./shopify-commerce/AGENTS.md) | Shopify — GraphQL Admin/Storefront APIs, Liquid, Online Store 2.0 themes, Hydrogen/Remix, Shopify Functions, checkout extensions, Polaris, and JS/TS/React patterns |
| [woocommerce-commerce](./woocommerce-commerce/AGENTS.md) | WooCommerce — plugin/extension architecture, hooks/filters, REST API, checkout blocks, payment gateways, HPOS, and PHP 8.x patterns |
| [salesforce-commerce](./salesforce-commerce/AGENTS.md) | Salesforce Commerce — B2C Commerce Cloud (SFRA, ISML, SCAPI, PWA Kit) and B2B/D2C Commerce on Lightning (Apex, LWC, Experience Builder), Einstein AI, and JS/TS/React patterns |
| [stripe-mpp](./stripe-mpp/AGENTS.md) | Machine Payments Protocol (MPP) — Stripe/Tempo HTTP 402 machine-to-machine payments, charge and session intents, mppx SDK, Tempo blockchain, SPTs, and service discovery |
| [medusa-commerce](./medusa-commerce/AGENTS.md) | Medusa v2 — open-source headless commerce with custom modules, DML data models, workflows, API routes, subscribers, admin extensions, Next.js storefronts, and TypeScript/Node.js patterns |
| [saleor-commerce](./saleor-commerce/AGENTS.md) | Saleor — open-source GraphQL-first headless commerce with Python/Django backend, App extensions, webhooks, Dashboard with App Bridge, Next.js storefronts, channels, typed attributes, and GraphQL/Python/Next.js patterns |
| [nlweb-protocol](./nlweb-protocol/AGENTS.md) | NLWeb (Natural Language Web) — Microsoft's open framework (R.V. Guha) for making any site agent-accessible via Schema.org + MCP, with /ask + /mcp endpoints, mixed-mode programming, pluggable LLM and retrieval providers (Azure AI Search, Qdrant, Snowflake Cortex, Cloudflare AutoRAG, etc.), and ChatGPT Apps SDK integration |
| [commerce-readiness](./commerce-readiness/AGENTS.md) | Scoped commerce readiness assessment — read-only probes and supplied evidence for fetch access, declared protocols (UCP, A2A, PAP), catalog markup, syndication, checkout, payment signals and trust metadata, reported as pass, fail, unknown, blocked or not-applicable with basis, limits, owner and next action |
| [spree-commerce](./spree-commerce/AGENTS.md) | Spree Commerce — open-source Rails e-commerce platform (BSD-3, since 2007, v5+) with consolidated `spree` umbrella gem, Tailwind/Hotwire Admin Dashboard, API v3 (flat JSON + OpenAPI 3.0) + legacy API v2, the @spree/sdk TypeScript SDK, Order/Payment/Shipment state machines, prepend-based decorators, Spree::Events bus + Webhooks 2.0, Promotions engine, Payment Sessions (Stripe/Adyen/PayPal), Multi-store + Markets + Marketplace, Next.js headless storefront, RSpec + spree_dev_tools, and PostgreSQL/Redis/Sidekiq/Docker deployment |
| [x402-agentic-payments](./x402-agentic-payments/AGENTS.md) | Implement and test x402 payment negotiation, facilitator integration, paid MCP tools, spending controls, and v1-to-v2 migration. |
| [trusted-agent-protocol](./trusted-agent-protocol/AGENTS.md) | Implement TAP merchant recognition, HTTP request signatures, trusted key management, consumer/payment binding checks, and offline cryptographic fixtures. |
| [commerce-agent-workflows](./commerce-agent-workflows/AGENTS.md) | Commerce agent workflows — design, catalog grounding, buyer journeys, change approval, trusted presentation and recorded behavior evaluations for buyer agents and merchant assistants, plus Personal Agent Protocol (PAP, Poppy) engagement for companies and personal agents |

## How to Use

Copy or symlink the plugin directories you need into your project. Your AI dev tool will automatically pick up the AGENTS.md files and the skills in `.agents/skills/`.
