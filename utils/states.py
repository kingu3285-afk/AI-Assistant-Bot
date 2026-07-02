from aiogram.fsm.state import State, StatesGroup


class GenerateImageStates(StatesGroup):
    waiting_for_prompt = State()


class EditImageStates(StatesGroup):
    waiting_for_instruction = State()  # user sent a photo, waiting for edit text
