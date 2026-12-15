import pytest

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_recipes(client):
    async def get(tool, **args):
        r = await client.call_tool("pp_" + tool, args)
        assert not r.is_error, r.content
        return r.structured_content

    assert (await get("categories"))["categories"]
    parent = await get("browse", category_key="1/غذاهای-سنتی")
    assert any(item["category_key"] == "16/خورش" for item in parent["categories"])
    sweets = await get("browse", category_key="13/کیک-شیرینی")
    assert any(item["category_key"] == "49/پای-تارت" for item in sweets["categories"])
    listings = await get("browse", category_key="49/پای-تارت", page=2)
    assert listings["recipes"]
    dish = (await get("search", query="مرغ"))["recipes"][0]
    recipe = await get("recipe", recipe_key=dish["recipe_key"])
    assert recipe["title"] == dish["title"] and recipe["ingredients"] and recipe["steps"]
