/**
 * Commercial copy of the public landing. Every claim maps to a capability verified in the backend
 * audits (backend/<service>/audit/FINAL_REPORT.md) and in frontend/app; see frontend/audit/LANDING_STRATEGY.md.
 * Do not add metrics, prices, customer names or testimonials here.
 */
export interface LandingFeature {
  id: string;
  icon: 'inbox' | 'context' | 'pipeline';
  title: string;
  text: string;
  points: readonly string[];
  shot: string;
  alt: string;
}

export const LANDING_FEATURES: readonly LandingFeature[] = [
  {
    id: 'bandeja',
    icon: 'inbox',
    title: 'Bandeja compartida con control humano',
    text: 'Las conversaciones de WhatsApp y del webchat llegan a una sola bandeja. El agente de IA atiende y cualquier persona del equipo puede tomar el control en un clic.',
    points: [
      'Toma y devolución de conversaciones con control de concurrencia: dos personas no responden lo mismo',
      'Vinculación de WhatsApp por código QR y webchat embebible en tu sitio',
      'Consentimiento por contacto: una baja bloquea los envíos automáticos'
    ],
    shot: 'conversations',
    alt: 'Bandeja de KronFlow con conversaciones filtradas por estado y el historial de mensajes de un cliente'
  },
  {
    id: 'contexto',
    icon: 'context',
    title: 'Un agente que responde con tu información',
    text: 'Carga catálogos, políticas y preguntas frecuentes. El agente responde con ese contexto, muestra las fuentes que usó y puedes probarlo en un simulador antes de publicarlo.',
    points: [
      'Documentos versionados con estados borrador, activo y obsoleto',
      'Simulador sin efectos: no crea propuestas ni consume la cuota real',
      'Varios agentes con revisiones publicadas y vuelta atrás'
    ],
    shot: 'business-context',
    alt: 'Contexto empresarial de KronFlow con el progreso del agente y la lista de documentos activos'
  },
  {
    id: 'pipeline',
    icon: 'pipeline',
    title: 'CRM y pipeline que se actualizan desde la conversación',
    text: 'Contactos, leads y oportunidades se mantienen al día. Cuando la IA sugiere un cambio, queda como propuesta tipada que una persona aprueba antes de ejecutarse una sola vez.',
    points: [
      'Pipeline por etapas con montos por moneda',
      'Propuestas de IA con aprobación humana y ejecución única',
      'Campañas con vista previa de audiencia elegible y exclusiones'
    ],
    shot: 'opportunities',
    alt: 'Pipeline de oportunidades de KronFlow organizado por etapas'
  }
];

export const LANDING_STEPS = [
  { title: 'Conecta tus canales', text: 'Vincula WhatsApp con un código QR, publica el webchat y configura el correo transaccional de tu empresa.' },
  { title: 'Carga tu contexto', text: 'Sube documentos o responde el asistente de configuración. Prueba las respuestas en el simulador.' },
  { title: 'El agente atiende y propone', text: 'Responde con fuentes, deriva a una persona cuando hace falta y sugiere cambios en el CRM.' },
  { title: 'Tu equipo decide', text: 'Revisa propuestas, toma conversaciones y mueve oportunidades. Todo queda en el registro de auditoría.' }
] as const;

export const LANDING_GUARANTEES = [
  { title: 'Aislamiento por empresa', text: 'Cada empresa opera en su propio esquema de PostgreSQL, resuelto desde la sesión y nunca desde la petición.' },
  { title: 'Acceso retirable y segundo factor', text: 'El navegador nunca guarda tokens, un acceso retirado se corta en menos de un minuto y gestionar la empresa exige segundo factor.' },
  { title: 'Auditoría encadenada', text: 'Los eventos de auditoría se encadenan por hash para detectar alteraciones.' },
  { title: 'Privacidad operable', text: 'Solicitudes de exportación y borrado, retención automática y registro de consentimientos.' },
  { title: 'Envíos durables', text: 'Mensajes, campañas y webhooks salen por una cola transaccional con reintentos controlados.' },
  { title: 'Permisos en el servidor', text: 'Cada ruta valida el rol en el backend; la interfaz nunca es la barrera de seguridad.' }
] as const;
