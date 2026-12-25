# LiveProb

Live football win probabilities. This file fixes the words for which matches there are and who sees them.

## Matches and who sees them

**Match list**:
Every match the server knows: the **Shared list** and all **Follows**.
_Avoid_: registry, store

**Shared list**:
The part of the **Match list** that everyone sees.
_Avoid_: lobby, public list

**Follow**:
A match kept on the **Match list** only for the devices that ask for it, such as one imported by its ESPN link.
_Avoid_: private match, import, subscription

**Lobby**:
The app's home screen. It shows the **Shared list**, this device's **Follows**, and the matches kept on the device itself.
_Avoid_: match list, home
