# -*- coding: utf-8 -*-
import os
import asyncio
import random
import logging
from typing import Dict, Optional, List

import discord
from discord import app_commands
from discord.ext import commands, tasks

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")

REG_EMOJI = "✅"
NUM_EMOJIS = ["1️⃣","2️⃣","3️⃣","4️⃣","5️⃣","6️⃣","7️⃣","8️⃣","9️⃣","🔟"]

logging.basicConfig(level=logging.INFO)

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True
intents.reactions = True

bot = commands.Bot(command_prefix="!", intents=intents)

class Player:
    def __init__(self, member: discord.Member):
        self.member = member
        self.alive = True
        self.role: str = "villager"

class MafiaGame:
    def __init__(self, guild: discord.Guild, channel: discord.TextChannel):
        self.guild = guild
        self.channel = channel
        self.state = "idle"
        self.players: Dict[int, Player] = {}
        self.mafia_ids: List[int] = []
        self.cop_id: Optional[int] = None
        self.doctor_id: Optional[int] = None
        self.day_number = 0
        self.signup_message: Optional[discord.Message] = None
        self.vote_message: Optional[discord.Message] = None
        self.current_votes: Dict[int,int] = {}
        self._mafia_votes: Dict[int,int] = {}  # mafia_id->target_id

    def alive_players(self):
        return [p for p in self.players.values() if p.alive]

    def alive_ids(self):
        return [p.member.id for p in self.alive_players()]

    def role_ar(self, role):
        return {"mafia":"مافيا","cop":"شرطي","doctor":"طبيب","villager":"قروي"}[role]

    async def start_signup(self):
        self.state = "signup"
        embed = discord.Embed(title="تسجيل اللاعبين", description=f"اضغط {REG_EMOJI} للاشتراك.\nالحد الأدنى 3، الأقصى 10.", color=0x2ecc71)
        msg = await self.channel.send(embed=embed)
        self.signup_message = msg
        await msg.add_reaction(REG_EMOJI)

    async def assign_roles(self):
        members = [p.member for p in self.players.values()]
        n = len(members)
        mafia_count = max(1, n//4)
        roles = ["mafia"]*mafia_count + ["doctor","cop"]
        roles += ["villager"]*(n-len(roles))
        random.shuffle(roles)
        for m, r in zip(members, roles):
            self.players[m.id].role = r
            if r=="mafia": self.mafia_ids.append(m.id)
            elif r=="doctor": self.doctor_id=m.id
            elif r=="cop": self.cop_id=m.id

    def check_winner(self):
        mafia_alive = len([i for i in self.mafia_ids if self.players[i].alive])
        villagers_alive = len([p for p in self.players.values() if p.alive and p.role!="mafia"])
        if mafia_alive==0: return "🎉 القرويون فازوا!"
        if mafia_alive>=villagers_alive: return "😈 المافيا فازت!"
        return None

    async def begin_day(self):
        self.state="day"
        self.day_number+=1
        embed = discord.Embed(title=f"🌞 اليوم {self.day_number}", description="صوتوا على من يعدم", color=0xf1c40f)
        names=[f"{NUM_EMOJIS[i]} — {p.member.mention}" for i,p in enumerate(self.alive_players())]
        embed.add_field(name="الأحياء", value="\n".join(names), inline=False)
        msg = await self.channel.send(embed=embed)
        self.vote_message=msg
        for i in range(len(names)):
            await msg.add_reaction(NUM_EMOJIS[i])
        await asyncio.sleep(60)
        await self.tally_votes()

    async def tally_votes(self):
        msg=await self.channel.fetch_message(self.vote_message.id)
        alive=self.alive_players()
        counts={}
        for i,p in enumerate(alive):
            for r in msg.reactions:
                if str(r.emoji)==NUM_EMOJIS[i]:
                    async for u in r.users():
                        if not u.bot and u.id in self.alive_ids():
                            counts[p.member.id]=counts.get(p.member.id,0)+1
        if not counts:
            await self.channel.send("لا يوجد إعدام اليوم.")
            await self.begin_night();return
        target=max(counts,key=counts.get)
        self.players[target].alive=False
        await self.channel.send(f"⛓️ تم إعدام {self.players[target].member.mention}, كان {self.role_ar(self.players[target].role)}.")
        winner=self.check_winner()
        if winner: await self.end_game(winner)
        else: await self.begin_night()

    async def begin_night(self):
        self.state="night"
        await self.channel.send("🌙 الليل بدأ...")
        alive=self.alive_players()
        names=[f"{NUM_EMOJIS[i]} — {p.member.display_name}" for i,p in enumerate(alive)]
        # send ephemeral messages
        # cop
        if self.cop_id and self.players[self.cop_id].alive:
            cp=self.players[self.cop_id].member
            view=discord.ui.View()
            for i,p in enumerate(alive):
                async def callback(interaction, pid=p.member.id):
                    if interaction.user.id!=cp.id: return
                    role=self.players[pid].role
                    await interaction.response.send_message(f"🔍 نتيجة التحقق: {self.players[pid].member.display_name} → {'مافيا' if role=='mafia' else 'ليس مافيا'}", ephemeral=True)
                b=discord.ui.Button(label=f"{p.member.display_name}",style=discord.ButtonStyle.secondary)
                b.callback=callback
                view.add_item(b)
            await self.channel.send(f"{cp.mention} اختر شخص للتحقق:", view=view, delete_after=60, silent=True)
        # doctor
        if self.doctor_id and self.players[self.doctor_id].alive:
            dp=self.players[self.doctor_id].member
            view=discord.ui.View()
            for i,p in enumerate(alive):
                async def callback(interaction, pid=p.member.id):
                    if interaction.user.id!=dp.id: return
                    self._protect=pid
                    await interaction.response.send_message(f"💉 اخترت حماية {self.players[pid].member.display_name}", ephemeral=True)
                b=discord.ui.Button(label=f"{p.member.display_name}",style=discord.ButtonStyle.success)
                b.callback=callback
                view.add_item(b)
            await self.channel.send(f"{dp.mention} اختر شخص لتحميه:", view=view, delete_after=60, silent=True)
        # mafia
        self._mafia_votes={}
        for mid in self.mafia_ids:
            if self.players[mid].alive:
                m=self.players[mid].member
                view=discord.ui.View()
                for i,p in enumerate(alive):
                    async def callback(interaction, pid=p.member.id):
                        if interaction.user.id!=m.id: return
                        self._mafia_votes[interaction.user.id]=pid
                        await interaction.response.send_message(f"😈 اخترت قتل {self.players[pid].member.display_name}", ephemeral=True)
                    b=discord.ui.Button(label=f"{p.member.display_name}",style=discord.ButtonStyle.danger)
                    b.callback=callback
                    view.add_item(b)
                await self.channel.send(f"{m.mention} اختر ضحية:", view=view, delete_after=60, silent=True)
        await asyncio.sleep(60)
        await self.resolve_night()

    async def resolve_night(self):
        # mafia target = majority
        target=None
        if self._mafia_votes:
            votes={}
            for v in self._mafia_votes.values():
                votes[v]=votes.get(v,0)+1
            target=max(votes,key=votes.get)
        if target and self.players[target].alive:
            if hasattr(self,"_protect") and self._protect==target:
                await self.channel.send(f"💉 محاولة قتل فشلت! {self.players[target].member.mention} تم حمايته.")
            else:
                self.players[target].alive=False
                await self.channel.send(f"💀 {self.players[target].member.mention} قُتل بالليل، كان {self.role_ar(self.players[target].role)}.")
        else:
            await self.channel.send("ليلة هادئة بلا ضحايا.")
        winner=self.check_winner()
        if winner: await self.end_game(winner)
        else: await self.begin_day()

    async def end_game(self,text):
        self.state="ended"
        await self.channel.send(f"🏁 انتهت اللعبة: {text}")

games={}

@bot.tree.command(name="ابدأ", description="ابدأ لعبة الماقيا")
async def start(interaction:discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    ch=interaction.channel
    if ch.id in games and games[ch.id].state!="ended":
        return await interaction.followup.send("في لعبة بالفعل.", ephemeral=True)
    g=MafiaGame(interaction.guild,ch)
    games[ch.id]=g
    await g.start_signup()
    await interaction.followup.send("✅ بدأ التسجيل.", ephemeral=True)

@bot.tree.command(name="انهاء", description="إنهاء اللعبة")
async def end(interaction:discord.Interaction):
    ch=interaction.channel
    if ch.id not in games: return await interaction.response.send_message("لا يوجد لعبة.",ephemeral=True)
    await games[ch.id].end_game("تم الإنهاء يدوياً")
    del games[ch.id]
    await interaction.response.send_message("تم إنهاء اللعبة.",ephemeral=True)

@bot.event
async def on_raw_reaction_add(payload):
    if payload.user_id==bot.user.id: return
    guild=bot.get_guild(payload.guild_id)
    ch=guild.get_channel(payload.channel_id)
    if ch.id not in games: return
    g=games[ch.id]
    if g.state=="signup" and g.signup_message and payload.message_id==g.signup_message.id and str(payload.emoji)==REG_EMOJI:
        m=guild.get_member(payload.user_id)
        if m.bot: return
        if m.id not in g.players:
            g.players[m.id]=Player(m)
            await ch.send(f"{m.mention} انضم. الآن {len(g.players)} لاعبين.")
        if len(g.players)>=3:
            await asyncio.sleep(5)
            if g.state=="signup":
                await g.assign_roles()
                await ch.send("🎬 بدأت اللعبة!")
                await g.begin_day()

@bot.event
async def on_ready():
    try:
        if GUILD_ID: await bot.tree.sync(guild=bot.get_guild(int(GUILD_ID)))
        else: await bot.tree.sync()
    except Exception as e: logging.error(e)
    logging.info(f"Ready {bot.user}")

def main():
    if not TOKEN: print("ضع توكن في DISCORD_TOKEN");return
    bot.run(TOKEN)

if __name__=="__main__": main()
