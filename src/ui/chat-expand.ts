import { createContext, useContext } from 'react';

/** Lets the chat of the open panel ask to grow or shrink it, without every panel passing the pair down. */
export type ChatExpand = { expanded: boolean; toggle: () => void };
export const ChatExpandContext = createContext<ChatExpand | null>(null);
export const useChatExpand = () => useContext(ChatExpandContext);

/** Only one panel is wide at a time, and only while it is the one on screen: another place or none resets it. */
export const expandedFor = (expandedId: string | null, selected: string | null) => expandedId !== null && expandedId === selected ? expandedId : null;
