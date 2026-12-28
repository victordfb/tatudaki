package com.tatudaki.store.archfixtures.rule6.catalog.application

import arrow.core.Either
import arrow.core.right
import com.tatudaki.store.sharedkernel.application.AdminCommand
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.CommandHandler

data class UnauditedRename(override val actor: String, override val reason: String?) : AdminCommand<Unit>

class UnauditedRenameHandler : CommandHandler<UnauditedRename, Unit> {
    override suspend fun handle(request: UnauditedRename): Either<AppError, Unit> = Unit.right()
}
