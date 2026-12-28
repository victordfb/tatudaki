package com.tatudaki.store.integration.domain

interface IntegrationEventRecorder {
    /**
     * Appends [event] inside the caller's transaction; fails without one.
     * Writers are serialized until commit so sequence order equals commit order:
     * call it as the last step of the business transaction.
     */
    fun record(event: NewIntegrationEvent)
}
