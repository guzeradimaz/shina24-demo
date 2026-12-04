from aiogram.fsm.state import State, StatesGroup


class BookFlow(StatesGroup):
    phone = State()


class AdminFlow(StatesGroup):
    extra_custom = State()
