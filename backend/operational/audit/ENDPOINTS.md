# ENDPOINTS — `backend/operational`

Inventario generado desde la aplicación real (`app.main:app`, introspección de rutas y dependencias), cruzado con los consumidores encontrados en el repositorio y con las rutas que la suite automatizada ejercitó por HTTP o WebSocket (instrumentación de `APIRoute.handle` durante la ejecución completa).

- **Operaciones:** 240 (239 HTTP + 1 WebSocket), todas analizadas.
- **Ejercitadas por pruebas HTTP/WS:** 48. El resto se cubre con pruebas de servicio directas (la mayoría de los módulos prueba la lógica sin pasar por HTTP) o queda sin prueba; la columna lo indica por fila.
- **Clasificación:** Correctamente implementado: 145; Corregido: 10; Corregido; mejora pendiente: 5; Corregido; parcialmente implementado: 1; Funcional con oportunidades de mejora: 4; Sin consumidores identificados en el repositorio: 75.
- **Transversal a todas las rutas:** sobre de error estándar, `500` controlado con `request_id` (OPS-P1-06), cabeceras de `HTTPException` preservadas (OPS-P2-02) e IDs de correlación validados (OPS-P2-03).
- **Esquemas de solicitud/respuesta y códigos:** el contrato tipado completo vive en `/openapi.json` (generado por FastAPI desde los modelos Pydantic de `app/schemas/`); esta tabla no lo duplica.
- "Sin consumidores identificados en el repositorio" no implica que sobren: pueden usarlos integraciones externas, operadores o futuras pantallas; ninguno se eliminó.

| Método | Ruta | Autenticación | Permiso | Handler | Propósito | Consumidores | Estados en pruebas | Clasificación | Hallazgos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GET | `/api/v1/agents` | JWT | agents.create | `api.v1.agents.list_endpoint` | List Endpoint | CRM | 403 | Correctamente implementado |  |
| POST | `/api/v1/agents/configure` | JWT | agents.create | `api.v1.agents.configure` | Configure | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/agents/{agent_id}` | JWT | agents.create | `api.v1.agents.get_endpoint` | Get Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/agents/{agent_id}` | JWT | agents.create | `api.v1.agents.update` | Update | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/agents/{agent_id}/publish` | JWT | agents.create | `api.v1.agents.publish_endpoint` | Publish Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/agents/{agent_id}/revisions` | JWT | agents.create | `api.v1.agents.revisions_endpoint` | Revisions Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/agents/{agent_id}/rollback` | JWT | agents.create | `api.v1.agents.rollback_endpoint` | Rollback Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ai-proposals` | JWT | users.read | `api.v1.ai_proposals.proposals_list` | Proposals List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ai-proposals` | JWT | crm.manage | `api.v1.ai_proposals.proposals_create` | Proposals Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ai-proposals/{proposal_id}` | JWT | users.read | `api.v1.ai_proposals.proposals_get` | Proposals Get | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/ai-proposals/{proposal_id}/approve` | JWT | crm.manage | `api.v1.ai_proposals.proposals_approve` | Proposals Approve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ai-proposals/{proposal_id}/execute` | JWT | crm.manage | `api.v1.ai_proposals.proposals_execute` | Proposals Execute | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ai-proposals/{proposal_id}/reject` | JWT | crm.manage | `api.v1.ai_proposals.proposals_reject` | Proposals Reject | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/analytics/activity` | JWT | users.read | `api.v1.analytics.activity` | Activity | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| POST | `/api/v1/analytics/ai-usage` | JWT | crm.manage | `api.v1.ai_extensions.ai_usage_create` | Ai Usage Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/analytics/ai-usage/summary` | JWT | users.read | `api.v1.ai_extensions.ai_usage_summary` | Ai Usage Summary | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/analytics/kpis` | JWT | users.read | `api.v1.analytics.kpis` | Kpis | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/analytics/summary` | JWT | users.read | `api.v1.analytics.summary` | Summary | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/attachments` | JWT | crm.manage | `api.v1.post_v1.attachments_register` | Attachments Register | — | sin prueba HTTP | Corregido | OPS-P0-01 |
| POST | `/api/v1/attachments/upload` | JWT | crm.manage | `api.v1.post_v1.attachments_upload` | Attachments Upload | — | 201, 401, 403 | Corregido | OPS-P0-01, P2-01 |
| GET | `/api/v1/attachments/{attachment_id}` | JWT | users.read | `api.v1.post_v1.attachments_get` | Attachments Get | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/attachments/{attachment_id}/download` | JWT | users.read | `api.v1.post_v1.attachments_download` | Attachments Download | — | sin prueba HTTP | Corregido | OPS-P0-01 |
| POST | `/api/v1/campaigns` | JWT | crm.manage | `api.v1.campaigns.campaigns_create` | Campaigns Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/dispatch-stub` | JWT | crm.manage | `api.v1.campaigns.campaigns_dispatch_stub` | Campaigns Dispatch Stub | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/{campaign_id}/approve` | JWT | crm.manage | `api.v1.campaigns.campaigns_approve` | Campaigns Approve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/{campaign_id}/preview` | JWT | crm.manage, users.read | `api.v1.campaigns.campaigns_preview` | Campaigns Preview | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/campaigns/{campaign_id}/{action}` | JWT | crm.manage | `api.v1.campaigns.campaigns_transition` | Campaigns Transition | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/channels/connections` | JWT | users.read | `api.v1.campaigns.connections_list` | Connections List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/channels/connections` | JWT | crm.manage | `api.v1.campaigns.connections_create` | Connections Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/channels/connections/{connection_id}/revoke` | JWT | crm.manage | `api.v1.campaigns.connections_revoke` | Connections Revoke | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/channels/connections/{connection_id}/rotate` | JWT | crm.manage | `api.v1.campaigns.connections_rotate` | Connections Rotate | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/channels/receipts` | JWT | crm.manage | `api.v1.campaigns.channels_receipts` | Channels Receipts | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/channels/unsubscribe` | JWT | crm.manage | `api.v1.campaigns.channels_unsubscribe` | Channels Unsubscribe | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/channels/unsubscribe-tokens` | JWT | crm.manage | `api.v1.campaigns.channels_issue_unsubscribe_token` | Channels Issue Unsubscribe Token | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/commerce/orders` | JWT | users.read | `api.v1.commerce.list_commerce_orders_endpoint` | List Commerce Orders Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/commerce/orders` | JWT | crm.manage | `api.v1.commerce.create_commerce_order_endpoint` | Create Commerce Order Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/commerce/orders/{order_id}/checkout-link` | JWT | crm.manage | `api.v1.commerce.create_checkout_link_endpoint` | Create Checkout Link Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/commerce/orders/{order_id}/events` | JWT | users.read | `api.v1.commerce.list_order_events_endpoint` | List Order Events Endpoint | — | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| POST | `/api/v1/commerce/orders/{order_id}/refund` | JWT | crm.manage | `api.v1.commerce.record_commerce_refund_endpoint` | Record Commerce Refund Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/google-calendar/appointments/{appointment_id}/push` | JWT | crm.manage | `api.v1.connectors.google_calendar_push_endpoint` | Google Calendar Push Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/google-calendar/sync` | JWT | crm.manage | `api.v1.connectors.google_calendar_sync_endpoint` | Google Calendar Sync Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/hubspot/sync` | JWT | crm.manage | `api.v1.connectors.hubspot_sync_endpoint` | Hubspot Sync Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/connectors/whatsapp-cloud/send` | JWT | crm.manage | `api.v1.connectors.whatsapp_cloud_send_endpoint` | Whatsapp Cloud Send Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/contacts` | JWT | users.read | `api.v1.contacts.list_contacts` | List Contacts | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| POST | `/api/v1/contacts` | JWT | crm.manage | `api.v1.contacts.create_contact` | Create Contact | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| POST | `/api/v1/contacts/backfill-points` | JWT | crm.manage | `api.v1.capture.backfill_points_endpoint` | Backfill Points Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/contacts/enrichments/{candidate_id}/apply` | JWT | crm.manage | `api.v1.ai_extensions.enrichment_apply` | Enrichment Apply | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/contacts/sources` | JWT | users.read | `api.v1.contacts.list_contact_sources` | List Contact Sources | CRM | 200, 403 | Correctamente implementado |  |
| GET | `/api/v1/contacts/{contact_id}` | JWT | users.read | `api.v1.contacts.get_contact` | Get Contact | CRM | 200, 403, 404, 422 | Correctamente implementado |  |
| PATCH | `/api/v1/contacts/{contact_id}` | JWT | crm.manage | `api.v1.contacts.update_contact_name` | Update Contact Name | CRM | 200, 403, 404, 409, 422 | Correctamente implementado |  |
| GET | `/api/v1/contacts/{contact_id}/consent-receipts` | JWT | audit.read | `api.v1.contacts.contact_consent_receipts` | Contact Consent Receipts | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/contacts/{contact_id}/enrichments` | JWT | crm.manage | `api.v1.ai_extensions.enrichment_propose` | Enrichment Propose | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/contacts/{contact_id}/lead` | JWT | crm.manage | `api.v1.contacts.start_contact_lead` | Start Contact Lead | CRM | 200, 401, 403, 404 | Correctamente implementado |  |
| POST | `/api/v1/contacts/{contact_id}/merge` | JWT | crm.manage | `api.v1.contacts.merge_contact_endpoint` | Merge Contact Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/contacts/{contact_id}/points` | JWT | crm.manage | `api.v1.contacts.update_contact_points` | Update Contact Points | CRM | 200, 403, 404, 409 | Correctamente implementado |  |
| GET | `/api/v1/contacts/{contact_id}/whatsapp-consent` | JWT | audit.read | `api.v1.contacts.contact_consent` | Contact Consent | CRM | 200, 401, 403, 404, 422 | Correctamente implementado |  |
| GET | `/api/v1/conversations` | JWT | users.read | `api.v1.conversations.list_endpoint` | List Endpoint | CRM | 200 | Correctamente implementado |  |
| GET | `/api/v1/conversations/handoff-history` | JWT | users.read | `api.v1.conversations.handoff_history` | Handoff History | CRM | 200, 401, 403, 422 | Correctamente implementado |  |
| GET | `/api/v1/conversations/{conversation_id}` | JWT | users.read | `api.v1.conversations.retrieve` | Retrieve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/agent-handoff` | JWT | crm.manage | `api.v1.conversations.conversation_agent_handoff` | Conversation Agent Handoff | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/conversations/{conversation_id}/agent-handoffs` | JWT | users.read | `api.v1.conversations.conversation_agent_handoffs` | Conversation Agent Handoffs | CRM | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| POST | `/api/v1/conversations/{conversation_id}/claim` | JWT | crm.manage | `api.v1.conversations.claim` | Claim | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/conversations/{conversation_id}/control` | JWT | users.read | `api.v1.conversations.get_control` | Get Control | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/email` | JWT | crm.manage | `api.v1.campaigns.conversation_send_email` | Conversation Send Email | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/conversations/{conversation_id}/handoff` | JWT | crm.manage | `api.v1.conversations.handoff` | Handoff | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/conversations/{conversation_id}/memory` | JWT | users.read | `api.v1.ai_extensions.memory_list` | Memory List | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/conversations/{conversation_id}/memory` | JWT | crm.manage | `api.v1.ai_extensions.memory_create` | Memory Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/conversations/{conversation_id}/messages` | JWT | users.read | `api.v1.conversations.messages` | Messages | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/messages` | JWT | crm.manage | `api.v1.conversations.send_reply` | Send Reply | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/read` | JWT | crm.manage | `api.v1.conversations.read` | Read | CRM | 200, 403 | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/resolve` | JWT | crm.manage | `api.v1.conversations.resolve` | Resolve | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/conversations/{conversation_id}/return-to-ai` | JWT | crm.manage | `api.v1.conversations.return_to_ai` | Return To Ai | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/domain-events/replay` | JWT | audit.read | `api.v1.domain_events.replay_endpoint` | Replay Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/domain-events/subscriptions` | JWT | crm.manage | `api.v1.domain_events.upsert_subscription_endpoint` | Upsert Subscription Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/domain-events/subscriptions/{subscriber_name}/ack` | JWT | crm.manage | `api.v1.domain_events.ack_subscription_endpoint` | Ack Subscription Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/domain-events/subscriptions/{subscriber_name}/poll` | JWT | audit.read | `api.v1.domain_events.poll_subscription_endpoint` | Poll Subscription Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/forms` | JWT | crm.manage | `api.v1.capture.create_form_endpoint` | Create Form Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/forms/{form_token}/submissions` | Firma / credencial propia | — | `api.v1.capture.submit_public_form` | Submit Public Form | Formulario público de terceros | 202, 429 | Corregido | OPS-P1-07, P1-02 |
| POST | `/api/v1/ingest/whatsapp/client` | Ingest / Baileys | — | `api.ingest.whatsapp.client` | Client | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/consent` | Ingest / Baileys | — | `api.ingest.whatsapp.consent` | Consent | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/consent` | Ingest / Baileys | — | `api.ingest.whatsapp.consent_update` | Consent Update | baileys-services | 200, 401 | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/customer` | Ingest / Baileys | — | `api.ingest.whatsapp.customer` | Customer | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/dashboard-messages` | Ingest / Baileys | — | `api.ingest.whatsapp.dashboard_messages` | Dashboard Messages | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/executives/assign` | Ingest / Baileys | — | `api.ingest.whatsapp.executive_assign` | Executive Assign | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/executives/link` | Ingest / Baileys | — | `api.ingest.whatsapp.executive_link` | Executive Link | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/handoff` | Ingest / Baileys | — | `api.ingest.whatsapp.handoff` | Handoff | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/inventory` | Ingest / Baileys | — | `api.ingest.whatsapp.inventory` | Inventory | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/lead` | Ingest / Baileys | — | `api.ingest.whatsapp.lead` | Lead | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/lead-classification` | Ingest / Baileys | — | `api.ingest.whatsapp.lead_classification` | Lead Classification | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/message` | Ingest / Baileys | — | `api.ingest.whatsapp.message` | Message | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/privacy-requests` | Ingest / Baileys | — | `api.ingest.whatsapp.privacy_request` | Privacy Request | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/receipts` | Ingest / Baileys | — | `api.ingest.whatsapp.receipts` | Receipts | baileys-services | 200, 401 | Correctamente implementado |  |
| GET | `/api/v1/ingest/whatsapp/runtime-ready` | Ingest / Baileys | — | `api.ingest.whatsapp.runtime_ready` |  | baileys-services | 200 | Correctamente implementado |  |
| POST | `/api/v1/ingest/whatsapp/status` | Ingest / Baileys | — | `api.ingest.whatsapp.status` | Status | baileys-services | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/credentials` | JWT | crm.manage | `api.v1.capture.issue_credential_endpoint` | Issue Credential Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/integrations/credentials/{credential_id}/revoke` | JWT | crm.manage | `api.v1.capture.revoke_credential_endpoint` | Revoke Credential Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/integrations/cursors` | JWT | users.read | `api.v1.integrations.sync_cursors_list` | Sync Cursors List | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/integrations/cursors` | JWT | crm.manage | `api.v1.integrations.sync_cursors_upsert` | Sync Cursors Upsert | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/integrations/leads` | Firma / credencial propia | — | `api.v1.capture.capture_integration_lead` | Capture Integration Lead | Integración externa con credencial acotada | sin prueba HTTP | Corregido | OPS-P1-02 |
| GET | `/api/v1/integrations/mappings` | JWT | users.read | `api.v1.integrations.external_mappings_list` | External Mappings List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/mappings` | JWT | crm.manage | `api.v1.integrations.external_mappings_upsert` | External Mappings Upsert | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/mappings/{mapping_id}/resolve` | JWT | crm.manage | `api.v1.integrations.external_mappings_resolve` | External Mappings Resolve | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/integrations/webhook-routes` | JWT | users.read | `api.v1.integrations.webhook_routes_list` | Webhook Routes List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/webhook-routes` | JWT | crm.manage | `api.v1.integrations.webhook_routes_create` | Webhook Routes Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/integrations/webhook-routes/{route_id}/deactivate` | JWT | crm.manage | `api.v1.integrations.webhook_routes_deactivate` | Webhook Routes Deactivate | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/leads` | JWT | users.read | `api.v1.leads.list_endpoint` | List Endpoint | CRM | 200 | Correctamente implementado |  |
| GET | `/api/v1/leads/{lead_id}` | JWT | users.read | `api.v1.leads.retrieve` | Retrieve | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/leads/{lead_id}` | JWT | crm.manage | `api.v1.leads.update` | Update | CRM | 200, 403, 404, 409, 422 | Correctamente implementado |  |
| GET | `/api/v1/leads/{lead_id}/activity` | JWT | audit.read | `api.v1.leads.activity` | Activity | CRM | 200, 403, 404 | Correctamente implementado |  |
| POST | `/api/v1/leads/{lead_id}/human-review` | JWT | crm.manage | `api.v1.leads.request_lead_human_review` | Request Lead Human Review | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/leads/{lead_id}/score-explanation` | JWT | users.read | `api.v1.leads.score_explanation` | Score Explanation | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/mcp` | Firma / credencial propia | — | `api.v1.mcp.mcp_jsonrpc_endpoint` | Mcp Jsonrpc Endpoint | CRM, Cliente MCP externo | 200, 401, 403 | Corregido | OPS-P1-02 |
| GET | `/api/v1/mcp-clients` | JWT | users.read | `api.v1.mcp_clients.list_remote_mcp_servers_endpoint` | List Remote Mcp Servers Endpoint | CRM, Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients` | JWT | crm.manage | `api.v1.mcp_clients.register_remote_mcp_server_endpoint` | Register Remote Mcp Server Endpoint | CRM, Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients/{server_id}/discover` | JWT | crm.manage | `api.v1.mcp_clients.discover_remote_mcp_tools_endpoint` | Discover Remote Mcp Tools Endpoint | Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients/{server_id}/invoke` | JWT | crm.manage | `api.v1.mcp_clients.invoke_remote_mcp_tool_endpoint` | Invoke Remote Mcp Tool Endpoint | Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/mcp-clients/{server_id}/revoke` | JWT | crm.manage | `api.v1.mcp_clients.revoke_remote_mcp_server_endpoint` | Revoke Remote Mcp Server Endpoint | CRM, Cliente MCP externo | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/notifications/external` | JWT | crm.manage | `api.v1.ai_extensions.notification_enqueue` | Notification Enqueue | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/notifications/external/{delivery_id}/receipt` | JWT | crm.manage | `api.v1.ai_extensions.notification_receipt` | Notification Receipt | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/ai-policy` | JWT | users.read | `api.v1.operational.ai_policy_read` | Ai Policy Read | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/operational/ai-policy` | JWT | crm.manage, users.read | `api.v1.operational.ai_policy_update` | Ai Policy Update | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/audit-events` | JWT | audit.read | `api.v1.operational.audit_events` | Audit Events | CRM | 200, 401, 403 | Correctamente implementado |  |
| GET | `/api/v1/operational/clientes` | JWT | users.read | `api.v1.operational.clientes` | Clientes | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/conversaciones` | JWT | users.read | `api.v1.operational.conversaciones` | Conversaciones | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/ejecutivos` | JWT | users.read | `api.v1.operational.ejecutivos` | Ejecutivos | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/inventario-vehiculos` | JWT | users.read | `api.v1.operational.inventario_vehiculos` | Inventario Vehiculos | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/leads` | JWT | users.read | `api.v1.operational.leads` | Leads | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/log-limpiezas` | JWT | audit.read | `api.v1.operational.log_limpiezas` | Log Limpiezas | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/log-limpiezas/verify-chain` | JWT | audit.read | `api.v1.operational.log_limpiezas_verify_chain` | Log Limpiezas Verify Chain | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/mensajes-dashboard` | JWT | users.read | `api.v1.operational.mensajes_dashboard` | Mensajes Dashboard | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/privacy-cases` | JWT | audit.read | `api.v1.operational.privacy_cases` | Privacy Cases | CRM | 200, 401, 403 | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases` | JWT | audit.read, crm.manage | `api.v1.operational.create_privacy_case_endpoint` | Create Privacy Case Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/operational/privacy-cases/{case_id}` | JWT | audit.read, crm.manage | `api.v1.operational.change_privacy_case` | Change Privacy Case | CRM | 200, 403, 404, 409, 422 | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/erase` | JWT | audit.read, crm.manage | `api.v1.operational.erase_privacy_case` | Erase Privacy Case | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/export` | JWT | audit.read, crm.manage | `api.v1.operational.export_privacy_case` | Export Privacy Case | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/rectify` | JWT | audit.read, crm.manage | `api.v1.operational.rectify_privacy_case_endpoint` | Rectify Privacy Case Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/operational/privacy-cases/{case_id}/restrict` | JWT | audit.read, crm.manage | `api.v1.operational.restrict_privacy_case_endpoint` | Restrict Privacy Case Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/retention-policy` | JWT | audit.read | `api.v1.operational.retention_policy_read` | Retention Policy Read | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/operational/retention-policy` | JWT | audit.read, crm.manage | `api.v1.operational.retention_policy_update` | Retention Policy Update | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/operational/retention/sweep` | JWT | audit.read, crm.manage | `api.v1.operational.retention_sweep` | Retention Sweep | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/operational/security-incidents` | JWT | audit.read | `api.v1.operational.security_incidents_list` | Security Incidents List | — | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| POST | `/api/v1/operational/security-incidents` | JWT | audit.read, crm.manage | `api.v1.operational.security_incidents_create` | Security Incidents Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PATCH | `/api/v1/operational/security-incidents/{incident_id}` | JWT | audit.read, crm.manage | `api.v1.operational.security_incidents_update` | Security Incidents Update | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/solicitudes-derechos` | JWT | audit.read | `api.v1.operational.solicitudes_derechos` | Solicitudes Derechos | — | 403 | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/operational/subprocessors` | JWT | audit.read | `api.v1.operational.subprocessors_list` | Subprocessors List | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| PUT | `/api/v1/operational/subprocessors/{provider_key}` | JWT | audit.read, crm.manage | `api.v1.operational.subprocessor_approve` | Subprocessor Approve | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/opportunities` | JWT | users.read | `api.v1.opportunities.opportunities_list` | Opportunities List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/opportunities` | JWT | crm.manage | `api.v1.opportunities.opportunities_create` | Opportunities Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/opportunities/stages` | JWT | users.read | `api.v1.opportunities.stages_list` | Stages List | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/opportunities/stages` | JWT | crm.manage | `api.v1.opportunities.stages_create` | Stages Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/opportunities/{opportunity_id}` | JWT | users.read | `api.v1.opportunities.opportunities_get` | Opportunities Get | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/opportunities/{opportunity_id}` | JWT | crm.manage | `api.v1.opportunities.opportunities_update` | Opportunities Update | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/opportunities/{opportunity_id}/activities` | JWT | crm.manage | `api.v1.opportunities.opportunities_add_activity` | Opportunities Add Activity | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/public/channels/unsubscribe/{token}` | Firma / credencial propia | — | `api.v1.campaigns.public_channels_unsubscribe` | Public Channels Unsubscribe | Enlace de baja en mensajes salientes | sin prueba HTTP | Corregido | OPS-P1-02 |
| GET | `/api/v1/public/webchat/{widget_key}/messages` | Firma / credencial propia | — | `api.v1.webchat.public_webchat_list_messages` | Public Webchat List Messages | Widget en sitio del cliente | sin prueba HTTP | Corregido; mejora pendiente | OPS-P1-04 · abierto P3-04 |
| POST | `/api/v1/public/webchat/{widget_key}/messages` | Firma / credencial propia | — | `api.v1.webchat.public_webchat_post_message` | Public Webchat Post Message | Widget en sitio del cliente | sin prueba HTTP | Corregido; mejora pendiente | OPS-P1-04, P1-02 · abierto P3-04 |
| POST | `/api/v1/public/webchat/{widget_key}/sessions` | Firma / credencial propia | — | `api.v1.webchat.public_webchat_create_session` | Public Webchat Create Session | Widget en sitio del cliente | 403 | Corregido; mejora pendiente | OPS-P1-04, P1-02 · abierto P3-04 |
| POST | `/api/v1/public/webhooks/commerce/mercadopago` | Firma / credencial propia | — | `api.v1.commerce.mercadopago_commerce_webhook_endpoint` | Mercadopago Commerce Webhook Endpoint | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401 | Corregido; mejora pendiente | OPS-P1-01, P2-01 · abierto P3-01 |
| POST | `/api/v1/public/webhooks/commerce/shopify` | Firma / credencial propia | — | `api.v1.commerce.shopify_commerce_webhook_endpoint` | Shopify Commerce Webhook Endpoint | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401 | Corregido | OPS-P1-01, P2-01 |
| GET | `/api/v1/public/webhooks/meta/{channel}` | Firma / credencial propia | — | `api.v1.integrations.public_meta_webhook_challenge` | Public Meta Webhook Challenge | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 403 | Correctamente implementado |  |
| POST | `/api/v1/public/webhooks/meta/{channel}` | Firma / credencial propia | — | `api.v1.integrations.public_meta_webhook_ingest` | Public Meta Webhook Ingest | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401 | Corregido | OPS-P2-01, P1-02 |
| POST | `/api/v1/public/webhooks/voice/twilio` | Firma / credencial propia | — | `api.v1.voice.twilio_voice_webhook_endpoint` | Twilio Voice Webhook Endpoint | Proveedor externo (Meta/Shopify/Mercado Pago/Twilio) | 200, 400, 401, 422 | Corregido; parcialmente implementado | OPS-P1-01, P2-01 · abierto P3-02 |
| POST | `/api/v1/scheduling/appointments` | JWT | crm.manage | `api.v1.post_v1.scheduling_confirm` | Scheduling Confirm | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/scheduling/appointments/{appointment_id}/cancel` | JWT | crm.manage | `api.v1.post_v1.scheduling_cancel` | Scheduling Cancel | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/scheduling/simulate` | JWT | users.read | `api.v1.post_v1.scheduling_simulate` | Scheduling Simulate | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/templates` | JWT | crm.manage | `api.v1.campaigns.templates_create` | Templates Create | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/tool-invocations` | JWT | users.read | `api.v1.tools.list_tool_invocations_endpoint` | List Tool Invocations Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/tool-invocations` | JWT | crm.manage | `api.v1.tools.invoke_tool_endpoint` | Invoke Tool Endpoint | CRM | 403 | Correctamente implementado |  |
| GET | `/api/v1/tools` | JWT | users.read | `api.v1.tools.list_tools_endpoint` | List Tools Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/tools` | JWT | crm.manage | `api.v1.tools.create_tool_endpoint` | Create Tool Endpoint | CRM | 403 | Correctamente implementado |  |
| PATCH | `/api/v1/tools/{tool_id}` | JWT | crm.manage | `api.v1.tools.update_tool_endpoint` | Update Tool Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/voice/calls` | JWT | users.read | `api.v1.voice.list_voice_calls_endpoint` | List Voice Calls Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/voice/calls` | JWT | crm.manage | `api.v1.voice.start_voice_call_endpoint` | Start Voice Call Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/voice/calls/{call_id}` | JWT | users.read | `api.v1.voice.get_voice_call_endpoint` | Get Voice Call Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/voice/calls/{call_id}/complete` | JWT | crm.manage | `api.v1.voice.complete_voice_call_endpoint` | Complete Voice Call Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/voice/calls/{call_id}/segments` | JWT | crm.manage | `api.v1.voice.append_voice_segment_endpoint` | Append Voice Segment Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/voice/calls/{call_id}/transfer` | JWT | crm.manage | `api.v1.voice.transfer_voice_call_endpoint` | Transfer Voice Call Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| WS | `/api/v1/voice/media-stream/{call_id}` | Firma / credencial propia | — | `api.v1.voice.twilio_media_stream_websocket` | Media stream de voz | Proveedor de voz (media stream) | 101 | Corregido; mejora pendiente | OPS-P1-05 · abierto P2-08 |
| GET | `/api/v1/webchat/widgets` | JWT | users.read | `api.v1.webchat.list_widgets_endpoint` | List Widgets Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/webchat/widgets` | JWT | crm.manage | `api.v1.webchat.create_widget_endpoint` | Create Widget Endpoint | CRM | 403 | Correctamente implementado |  |
| PATCH | `/api/v1/webchat/widgets/{widget_id}` | JWT | crm.manage | `api.v1.webchat.update_widget_endpoint` | Update Widget Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/webhooks/deliveries/{delivery_id}/attempt` | JWT | crm.manage | `api.v1.post_v1.webhooks_attempt` | Webhooks Attempt | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/webhooks/subscriptions` | JWT | crm.manage | `api.v1.post_v1.webhooks_create` | Webhooks Create | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/webhooks/subscriptions/{subscription_id}/deliveries` | JWT | crm.manage | `api.v1.post_v1.webhooks_enqueue` | Webhooks Enqueue | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| GET | `/api/v1/workflow-runs` | JWT | users.read | `api.v1.workflows.list_workflow_runs_endpoint` | List Workflow Runs Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/workflow-runs/{run_id}` | JWT | users.read | `api.v1.workflows.get_workflow_run_endpoint` | Get Workflow Run Endpoint | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/api/v1/workflow-runs/{run_id}/cancel` | JWT | crm.manage | `api.v1.workflows.cancel_workflow_run_endpoint` | Cancel Workflow Run Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/workflows` | JWT | users.read | `api.v1.workflows.list_workflows_endpoint` | List Workflows Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows` | JWT | crm.manage | `api.v1.workflows.create_workflow_endpoint` | Create Workflow Endpoint | CRM | 201, 403 | Correctamente implementado |  |
| POST | `/api/v1/workflows/process-tick` | JWT | crm.manage | `api.v1.workflows.process_workflows_tick_endpoint` | Process Workflows Tick Endpoint | CRM | 403 | Correctamente implementado |  |
| GET | `/api/v1/workflows/templates` | JWT | users.read | `api.v1.workflows.workflow_templates_endpoint` | Workflow Templates Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/api/v1/workflows/{workflow_id}` | JWT | users.read | `api.v1.workflows.get_workflow_endpoint` | Get Workflow Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/api/v1/workflows/{workflow_id}/draft` | JWT | crm.manage | `api.v1.workflows.update_workflow_draft_endpoint` | Update Workflow Draft Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows/{workflow_id}/publish` | JWT | crm.manage | `api.v1.workflows.publish_workflow_endpoint` | Publish Workflow Endpoint | CRM | 422 | Corregido | OPS-P1-03 |
| GET | `/api/v1/workflows/{workflow_id}/revisions` | JWT | users.read | `api.v1.workflows.list_workflow_revisions_endpoint` | List Workflow Revisions Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows/{workflow_id}/simulate` | JWT | crm.manage | `api.v1.workflows.simulate_workflow_endpoint` | Simulate Workflow Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| POST | `/api/v1/workflows/{workflow_id}/validate` | JWT | crm.manage | `api.v1.workflows.validate_workflow_endpoint` | Validate Workflow Endpoint | CRM | sin prueba HTTP | Correctamente implementado |  |
| GET | `/health` | Ninguna | — | `main.health` | Health | Orquestador / Compose | sin prueba HTTP | Correctamente implementado |  |
| GET | `/healthz` | Ninguna | — | `main.healthz` | Healthz | Orquestador / Compose | 200 | Correctamente implementado |  |
| POST | `/internal/migrations/run-all` | X-Internal-Token | — | `api.internal.migrations.run_all` | Run All | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/internal/tenants/provision` | X-Internal-Token | — | `api.internal.tenants.provision` | Provision | auth | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/activate` | X-Internal-Token | — | `api.internal.tenants.activate` | Activate | auth | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/agents/resolve` | X-Internal-Token | — | `api.internal.context.resolve_active_agent_endpoint` | Resolve Active Agent Endpoint | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/ai-policy` | X-Internal-Token | — | `api.internal.context.get_ai_policy_internal` | Get Ai Policy Internal | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/ai-usage` | X-Internal-Token | — | `api.internal.context.record_ai_usage_internal` | Record Ai Usage Internal | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/conversations/{conversation_id}/memory` | X-Internal-Token | — | `api.internal.context.conversation_memory_endpoint` | Conversation Memory Endpoint | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/conversations/{conversation_id}/traces` | X-Internal-Token | — | `api.internal.context.traces_for_conversation` | Traces For Conversation | agent-core | sin prueba HTTP | Funcional con oportunidades de mejora | abierto OPS-P2-09 |
| GET | `/internal/tenants/{tenant_id}/context/documents` | X-Internal-Token | — | `api.internal.context.list_documents` | List Documents | agent-core, auth | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/documents` | X-Internal-Token | — | `api.internal.context.create_document` | Create Document | agent-core, auth | sin prueba HTTP | Correctamente implementado |  |
| DELETE | `/internal/tenants/{tenant_id}/context/documents/{document_id}` | X-Internal-Token | — | `api.internal.context.delete_document` | Delete Document | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/documents/{document_id}` | X-Internal-Token | — | `api.internal.context.get_document` | Get Document | agent-core | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/internal/tenants/{tenant_id}/context/documents/{document_id}` | X-Internal-Token | — | `api.internal.context.patch_document` | Patch Document | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/proposals` | X-Internal-Token | — | `api.internal.context.create_proposal_internal` | Create Proposal Internal | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/retrieve` | X-Internal-Token | — | `api.internal.context.retrieve` | Retrieve | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/rules` | X-Internal-Token | — | `api.internal.context.rules_list` | Rules List | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/rules` | X-Internal-Token | — | `api.internal.context.rules_create` | Rules Create | agent-core | sin prueba HTTP | Correctamente implementado |  |
| DELETE | `/internal/tenants/{tenant_id}/context/rules/{rule_id}` | X-Internal-Token | — | `api.internal.context.rules_delete` | Rules Delete | agent-core | sin prueba HTTP | Correctamente implementado |  |
| PATCH | `/internal/tenants/{tenant_id}/context/rules/{rule_id}` | X-Internal-Token | — | `api.internal.context.rules_patch` | Rules Patch | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/setup-sessions` | X-Internal-Token | — | `api.internal.context.setup_create` | Setup Create | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/setup-sessions/{session_id}/generate-context` | X-Internal-Token | — | `api.internal.context.setup_generate` | Setup Generate | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/setup-sessions/{session_id}/messages` | X-Internal-Token | — | `api.internal.context.setup_message` | Setup Message | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/status` | X-Internal-Token | — | `api.internal.context.get_status` | Get Status | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/context/traces` | X-Internal-Token | — | `api.internal.context.traces_create` | Traces Create | agent-core | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/context/traces/{trace_id}` | X-Internal-Token | — | `api.internal.context.traces_get` | Traces Get | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/demo-seed` | X-Internal-Token | — | `api.internal.tenants.seed_demo_data` | Seed Demo Data | auth | 200 | Correctamente implementado |  |
| DELETE | `/internal/tenants/{tenant_id}/purge` | X-Internal-Token | — | `api.internal.tenants.purge_tenant` | Purge Tenant | auth | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/rotate-ingest-key` | X-Internal-Token | — | `api.internal.tenants.rotate_key` | Rotate Key | auth | sin prueba HTTP | Correctamente implementado |  |
| GET | `/internal/tenants/{tenant_id}/runtime` | X-Internal-Token | — | `api.internal.tenants.get_runtime` | Get Runtime | agent-core | sin prueba HTTP | Correctamente implementado |  |
| POST | `/internal/tenants/{tenant_id}/suspend` | X-Internal-Token | — | `api.internal.tenants.suspend` | Suspend | auth | sin prueba HTTP | Correctamente implementado |  |
| GET | `/readyz` | Ninguna | — | `main.readyz` | Readyz | Orquestador / Compose / agent-core | sin prueba HTTP | Correctamente implementado | doc corregida OPS-P2-06 |
| POST | `/turns/claim` | Ingest / Baileys | — | `api.ingest.turns.claim` |  | — | 200, 401, 403, 422 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/enqueue` | Ingest / Baileys | — | `api.ingest.turns.enqueue` |  | — | 202, 422 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/next` | Ingest / Baileys | — | `api.ingest.turns.next_job` |  | — | 200, 401 | Sin consumidores identificados en el repositorio |  |
| GET | `/turns/{turn_id}` | Ingest / Baileys | — | `api.ingest.turns.read` |  | — | 200 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/begin-send` | Ingest / Baileys | — | `api.ingest.turns.begin_send` |  | — | 200 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/complete` | Ingest / Baileys | — | `api.ingest.turns.complete` |  | — | 200 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/prepare` | Ingest / Baileys | — | `api.ingest.turns.prepare` |  | — | 200, 409 | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/reconcile` | Ingest / Baileys | — | `api.ingest.turns.reconcile` |  | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/release` | Ingest / Baileys | — | `api.ingest.turns.release` |  | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
| POST | `/turns/{turn_id}/retry` | Ingest / Baileys | — | `api.ingest.turns.retry_job` |  | — | sin prueba HTTP | Sin consumidores identificados en el repositorio |  |
