// Assistant types, read from the live contract.
import type { paths } from '@/api/live-schema';

type Json<T> = T extends { content: { 'application/json': infer B } } ? B : never;
type Path = paths['/api/v1/assistant/conversations/{conversation_id}'];

export type ConversationList = Json<paths['/api/v1/assistant/conversations']['get']['responses'][200]>;
export type ConversationRow = ConversationList['items'][number];
export type HistoryChange = paths['/api/v1/assistant/conversations/{conversation_id}/organize']['post']['requestBody']['content']['application/json'];
export type Conversation = Json<Path['get']['responses'][200]>;
export type Message = Conversation['messages'][number];
export type ChatResult = NonNullable<Message['result']>;
export type Source = Conversation['available_sources'][number];
export type AgentName = ConversationRow['agent'];
export type Scope = ConversationRow['scope'];
export type NewConversationBody = paths['/api/v1/assistant/conversations']['post']['requestBody']['content']['application/json'];
type Send = paths['/api/v1/assistant/conversations/{conversation_id}/messages']['post'];
export type MessageBody = Send['requestBody']['content']['application/json'];
export type MessageResult = Json<Send['responses'][202]>;
type TurnPath = paths['/api/v1/assistant/turns/{turn_id}/draft'];
export type DraftRead = Json<TurnPath['get']['responses'][200]>;
export type DraftSubmission = NonNullable<TurnPath['post']['requestBody']>['content']['application/json'];
export type DraftOptions = Json<paths['/api/v1/assistant/turns/{turn_id}/draft-options']['get']['responses'][200]>;
export type StartResult = Json<paths['/api/v1/assistant/turns/{turn_id}/start']['post']['responses'][200]>;
export type IntakeOptions = Json<paths['/api/v1/projects/{case_id}/intake-sources']['get']['responses'][200]>;
export type UploadedImage = Json<paths['/api/v1/cases/{case_id}/files']['post']['responses'][200]>;
